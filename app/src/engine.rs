//! Startet die Python-Engine (`tarnkappe engine <ordner>`) und spricht JSON-Zeilen über stdin/stdout.
//! Kein Netzwerk: die Engine ist ein Kindprozess.

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{Receiver, Sender, channel};

use crate::model::Event;

pub struct Engine {
    child: Child,
    stdin: ChildStdin,
    pub events: Receiver<Event>,
}

impl Engine {
    pub fn spawn(workspace: &Path, wake: impl Fn() + Send + 'static) -> Result<Engine, String> {
        let (program, mut args) = engine_command();
        args.push("engine".into());
        args.push(workspace.to_string_lossy().into_owned());
        let mut cmd = Command::new(&program);
        cmd.args(&args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: kein Konsolenfenster
        }
        let mut child = cmd.spawn().map_err(|e| {
            format!("Die Tarnkappe-Engine konnte nicht gestartet werden ({}): {e}", program.display())
        })?;
        let stdin = child.stdin.take().ok_or("Kein Kanal zur Engine")?;
        let stdout = child.stdout.take().ok_or("Kein Kanal von der Engine")?;
        let (tx, rx): (Sender<Event>, Receiver<Event>) = channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                let ev = serde_json::from_str(&line)
                    .unwrap_or_else(|e| Event::Error { message: format!("Unlesbare Antwort der Engine: {e}") });
                if tx.send(ev).is_err() {
                    break;
                }
                wake();
            }
            let _ = tx.send(Event::Error { message: "Die Engine wurde beendet.".into() });
            wake();
        });
        Ok(Engine { child, stdin, events: rx })
    }

    pub fn send(&mut self, cmd: serde_json::Value) {
        let _ = writeln!(self.stdin, "{cmd}");
        let _ = self.stdin.flush();
    }
}

impl Drop for Engine {
    fn drop(&mut self) {
        self.send(serde_json::json!({"cmd": "quit"}));
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        while std::time::Instant::now() < deadline {
            if let Ok(Some(_)) = self.child.try_wait() {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        let _ = self.child.kill();
    }
}

/// TARNKAPPE_ENGINE (Programm) und TARNKAPPE_ENGINE_ARGS (Vorab-Argumente) überschreiben die Suche,
/// sonst `tarnkappe` aus PATH oder dem uv-Tool-Ordner.
fn engine_command() -> (PathBuf, Vec<String>) {
    if let Ok(p) = std::env::var("TARNKAPPE_ENGINE") {
        let args = std::env::var("TARNKAPPE_ENGINE_ARGS")
            .map(|a| a.split_whitespace().map(String::from).collect())
            .unwrap_or_default();
        return (PathBuf::from(p), args);
    }
    let exe = if cfg!(windows) { "tarnkappe.exe" } else { "tarnkappe" };
    let mut candidates: Vec<PathBuf> = std::env::var_os("PATH")
        .map(|p| std::env::split_paths(&p).map(|d| d.join(exe)).collect())
        .unwrap_or_default();
    if let Some(home) = dirs::home_dir() {
        candidates.push(home.join(".local").join("bin").join(exe));
    }
    let found = candidates.into_iter().find(|p| p.is_file()).unwrap_or_else(|| PathBuf::from(exe));
    (found, vec![])
}
