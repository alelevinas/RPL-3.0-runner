import os
import logging
from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown
import receiver
from prewarmer import Prewarmer

QUEUE_URL = os.environ.get("QUEUE_URL", "amqp://guest:guest@localhost:5672")
QUEUE_ACTIVITIES_NAME = os.environ.get("QUEUE_ACTIVITIES_NAME", "hello")

app = Celery("rpl_runner", broker=QUEUE_URL, backend="rpc://")
# How many submissions this worker grades at once. 1 by default, like the worker it replaces: on GKE
# they all share the one runner container in the pod, which is capped at 0.3 CPU.
app.conf.worker_concurrency = int(os.environ.get("WORKER_CONCURRENCY", "1"))

# Acknowledge a submission only once it's graded. By default Celery acknowledges on receipt, so when
# a preemptible node was reclaimed mid-grading the job was already gone from RabbitMQ and the
# submission stayed in PROCESSING for good. With these, RabbitMQ hands it to the next worker; the
# API refuses a second result (409) and the receiver skips submissions that are already graded.
app.conf.task_acks_late = True
app.conf.task_reject_on_worker_lost = True
# Take one job at a time: a prefetched job would also be lost with the node.
app.conf.worker_prefetch_multiplier = 1

# One pool per worker process. Celery forks its pool processes after this module is imported, so a
# pool created here would be copied into every process, and two processes could hand out the same
# container at once. Each process builds and cleans up its own instead.
prewarmer = None


@worker_process_init.connect
def init_prewarmer(**_kwargs):
    global prewarmer
    if int(os.environ.get("RUNNER_POOL_SIZE", "2")) == 0:
        # No Docker to start containers from (GKE): every submission goes to URL_RUNNER.
        logging.info("RUNNER_POOL_SIZE is 0: not pre-warming runner containers, using URL_RUNNER")
        return
    try:
        prewarmer = Prewarmer()
        prewarmer.prewarm()
    except Exception as e:
        logging.error(f"Initial prewarm failed: {e}")


@worker_process_shutdown.connect
def cleanup_prewarmer(**_kwargs):
    if prewarmer is not None:
        prewarmer.cleanup()


MAX_RETRIES = 3
# A program that takes the runner down would do it again on every retry, and each time the next
# submissions wait for it to restart. The second try is for a runner that went away by itself.
MAX_RETRIES_AFTER_CRASH = 1

CRASHED_MESSAGE = (
    "El corrector se cortó dos veces al ejecutar esta entrega. Suele pasar cuando el programa usa "
    "demasiada memoria. Revisalo y volvé a enviarla."
)
NOT_GRADED_MESSAGE = (
    "No pudimos corregir esta entrega por un problema del corrector. Volvé a enviarla y, si vuelve a "
    "pasar, avisale a tu docente."
)


@app.task(name="process_submission", bind=True, max_retries=MAX_RETRIES)
def process_submission(self, decoded_message):
    logging.info(f"Processing submission: {decoded_message}")
    subm, lang = decoded_message.split()
    
    try:
        # Update status to PROCESSING as soon as we start
        try:
            # Module-level double-underscore functions are accessible but conventionally private.
            # We call it to ensure the backend knows we are working on it.
            receiver.__update_submission_status(subm, "PROCESSING")
        except receiver.AlreadyGraded:
            logging.info(f"Submission {subm} already graded, skipping this delivery")
            return
        except Exception as e:
            logging.warning(f"Failed to update status to PROCESSING for {subm}: {e}")

        runner_url = prewarmer.get_container_url(lang) if prewarmer else None
        if runner_url:
            logging.info(f"Using pre-warmed container at {runner_url} for {lang}")
            try:
                receiver.ejecutar(subm, lang, runner_url=runner_url)
            finally:
                # Single use: always remove it, also when the run fails (it used to be left running).
                prewarmer.release(runner_url)
        else:
            logging.warning(f"No pre-warmed container for {lang}, falling back to standard execution")
            receiver.ejecutar(subm, lang)

    except Exception as e:
        logging.error(f"Error in process_submission: {e}")
        crashed = isinstance(e, receiver.RunnerCrashed)
        if self.request.retries < (MAX_RETRIES_AFTER_CRASH if crashed else MAX_RETRIES):
            raise self.retry(exc=e, countdown=5)
        if isinstance(e, receiver.RunnerUnavailable):
            # Nothing wrong with this submission. The API re-sends the ones that don't move, and gives
            # them a final result if that keeps failing (requeue_stuck_submissions).
            raise
        logging.error(f"Giving up on submission {subm}, saving an error as its result")
        receiver.post_error_result(subm, CRASHED_MESSAGE if crashed else NOT_GRADED_MESSAGE)

if __name__ == "__main__":
    app.start()
