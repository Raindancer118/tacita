//! Stirbt die Engine beim Start (z. B. fehlende DLL auf einem frischen Windows), muss die App den Grund zeigen,
//! nicht nur „Die Engine wurde beendet.“. Eigene Testdatei, weil TACITA_ENGINE prozessweit gilt.
#![cfg(unix)]

use std::os::unix::fs::PermissionsExt;
use std::time::{Duration, Instant};

use tacita_app::engine::Engine;
use tacita_app::model::Event;

#[test]
fn engine_crash_reason_reaches_the_user() {
    let dir = std::env::temp_dir().join(format!("tacita-crash-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let fake = dir.join("engine.sh");
    std::fs::write(&fake, "#!/bin/sh\necho 'Traceback (most recent call last):' >&2\n\
        echo 'ImportError: DLL load failed while importing _extra' >&2\nexit 1\n").unwrap();
    std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o755)).unwrap();
    unsafe {
        std::env::set_var("TACITA_ENGINE", &fake);
        std::env::set_var("TACITA_LOG_DIR", &dir);
    }

    let engine = Engine::spawn(&dir, || {}).expect("Engine startet");
    let end = Instant::now() + Duration::from_secs(10);
    let mut message = None;
    while Instant::now() < end && message.is_none() {
        if let Ok(Event::Error { message: m, .. }) = engine.events.recv_timeout(Duration::from_millis(200)) {
            message = Some(m);
        }
    }
    let message = message.expect("Fehlermeldung kam an");
    assert!(message.contains("Die Engine wurde beendet"), "{message}");
    assert!(message.contains("ImportError: DLL load failed while importing _extra"), "{message}");
    let log = std::fs::read_to_string(dir.join("engine.log")).unwrap();
    assert!(log.contains("Traceback"), "{log}");
    drop(engine);
    let _ = std::fs::remove_dir_all(&dir);
}
