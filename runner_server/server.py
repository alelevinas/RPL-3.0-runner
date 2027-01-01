import os
import signal
from flask import Flask, flash, request, redirect, url_for
from werkzeug.utils import secure_filename
import json

import limits
from executor import process
from leftovers import remove_ipc, remove_leftovers

UPLOAD_FOLDER = '/home/runner'
ALLOWED_EXTENSIONS = {'tar'}

app = Flask(__name__)

# In the image, whose first process is gunicorn. Anywhere else, a program started in the background can also
# have 1 as its parent, and then this would end everything that its user has open.
limits.ALONE_IN_CONTAINER = os.environ.get("RPL_RUNNER_CONTAINER") == "1" and os.getppid() == 1

def clean_up():
    """Leaves the server ready for the next submission."""
    nothing_left = limits.kill_started()
    try:
        remove_leftovers()
        remove_ipc()
    except Exception:
        app.logger.exception("Could not clean up")  # the submission that has just ended keeps its result
    if not nothing_left and limits.ALONE_IN_CONTAINER:
        # They would slow down or stop the next submissions. gunicorn sends this answer and ends, and
        # Kubernetes starts a clean container.
        app.logger.error("Some of the submission's processes are still running: restarting")
        os.kill(os.getppid(), signal.SIGTERM)

if limits.ALONE_IN_CONTAINER:
    clean_up()  # what was left when gunicorn replaced the previous server

def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/health')
def health():
    return "pong"

@app.route('/', methods=['POST'])
def upload_file():
    # check if the post request has the file part
    if 'file' not in request.files:
        flash('No file part')
        return redirect(request.url)
    file = request.files['file']
    # if user does not select file, browser also
    # submit an empty part without filename
    if file.filename == '':
        flash('No selected file')
        return redirect(request.url)
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        dir = os.path.join(UPLOAD_FOLDER, filename)
        file.save(dir)
        cflags = request.form['cflags']
        lang = request.form['lang']
        test_mode = request.form['test_mode']
        # Vamos a tener que poner los flags como argumento, no podemos dejarlo como CFLAGS env variable
        try:
            result = process(lang=lang, test_mode=test_mode, filename=dir, cflags=cflags)
        except Exception as e:
            # Not a result: the worker tries again, and tells the student if it keeps failing.
            app.logger.exception("Could not grade the submission")
            return json.dumps({"grader_error": str(e)}), 500
        finally:
            clean_up()
        return json.dumps(result)






            