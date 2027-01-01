//! Runs one Rust test for nextest (see rust_Makefile): `rust_run_test <test program> <its arguments>`.
//!
//! Fails the ones that end well without reaching their end, which is what `std::process::exit(0)` does, and
//! keeps only the end of what they print. It's here because nextest can only give the whole output, in an
//! XML file that a test that prints a lot would fill. Compiled in the Dockerfile.

use std::io::{Read, Write};
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::process::{exit, Command, Stdio};
use std::sync::mpsc::{sync_channel, RecvTimeoutError};
use std::time::Duration;

const END_OF_TEST: &[u8] = b"test result: ok";
const KEPT: usize = 64 * 1024;
/// What the test leaves running can keep the output open.
const WAIT_AFTER_END: Duration = Duration::from_millis(100);

extern "C" {
    fn signal(number: i32, handler: usize) -> usize;
    fn raise(number: i32) -> i32;
}

fn main() {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let mut command = Command::new(&args[0]);
    command.args(&args[1..]);
    if args.iter().any(|arg| arg == "--list") {
        panic!("{}", command.exec());
    }

    let mut child = command.stdout(Stdio::piped()).spawn().expect("the test doesn't start");
    let mut stdout = child.stdout.take().unwrap();
    let (sender, receiver) = sync_channel::<Vec<u8>>(4);
    std::thread::spawn(move || {
        let mut buffer = vec![0; 64 * 1024];
        while let Ok(size @ 1..) = stdout.read(&mut buffer) {
            if sender.send(buffer[..size].to_vec()).is_err() {
                break;
            }
        }
    });

    let mut output = Vec::new();
    let mut ended = false;
    loop {
        match receiver.recv_timeout(WAIT_AFTER_END) {
            Ok(data) => {
                output.extend(data);
                let extra = output.len().saturating_sub(KEPT);
                output.drain(..extra);
            }
            Err(RecvTimeoutError::Timeout) if !ended => ended = matches!(child.try_wait(), Ok(Some(_))),
            Err(_) => break,
        }
    }
    let status = child.wait().expect("the test doesn't end");
    let _ = std::io::stdout().write_all(&output);
    let _ = std::io::stdout().flush();

    if let Some(number) = status.signal() {
        // The same one, so that nextest reports it.
        unsafe {
            signal(number, 0);
            raise(number);
        }
    }
    let reached_its_end = output.windows(END_OF_TEST.len()).any(|part| part == END_OF_TEST);
    exit(match status.code() {
        Some(0) if !reached_its_end => 1,
        code => code.unwrap_or(1),
    });
}
