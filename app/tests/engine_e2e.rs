//! Echte Engine: läuft, wenn TARNKAPPE_ENGINE auf das `tarnkappe`-Programm zeigt.

use std::time::{Duration, Instant};

use tarnkappe_app::engine::Engine;
use tarnkappe_app::model::{Event, Model};

#[test]
fn client_drives_real_engine() {
    if std::env::var("TARNKAPPE_ENGINE").is_err() {
        eprintln!("übersprungen: TARNKAPPE_ENGINE nicht gesetzt");
        return;
    }
    let dir = std::env::temp_dir().join(format!("tarnkappe-e2e-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join("Eingang")).unwrap();
    std::fs::write(dir.join("einstellungen.yaml"), "optionen:\n  ki_erkennung: false\n  prozesse: 1\n").unwrap();
    std::fs::copy(concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/preview.png"),
                  dir.join("Eingang").join("brief.png")).unwrap();
    let mut engine = Engine::spawn(&dir, || {}).expect("Engine startet");
    let mut model = Model::default();
    let mut wait_for = |engine: &mut Engine, model: &mut Model, want: fn(&Event) -> bool| {
        let end = Instant::now() + Duration::from_secs(300);
        while Instant::now() < end {
            if let Ok(ev) = engine.events.recv_timeout(Duration::from_millis(200)) {
                assert!(!matches!(ev, Event::Error { .. }), "{ev:?}");
                let hit = want(&ev);
                model.apply(ev, 0.0);
                if hit {
                    return;
                }
            }
        }
        panic!("Zeitüberschreitung");
    };
    wait_for(&mut engine, &mut model, |e| matches!(e, Event::Ready { .. }));
    engine.send(serde_json::json!({"cmd": "add_term", "text": "Kardiologie"}));
    wait_for(&mut engine, &mut model, |e| matches!(e, Event::State(_)));
    assert!(model.state.terms.iter().any(|t| t.text == "Kardiologie"));
    engine.send(serde_json::json!({"cmd": "start"}));
    wait_for(&mut engine, &mut model, |e| matches!(e, Event::Done { .. }));
    assert_eq!(model.summary.as_ref().map(|s| s.ok + s.pruefen), Some(1));
    assert!(!model.pending.is_empty() || !model.shown.is_empty(), "Vorschau kam an");
    assert!(dir.join("Ausgang").join("brief.pdf").exists());
    drop(engine);
    let _ = std::fs::remove_dir_all(&dir);
}
