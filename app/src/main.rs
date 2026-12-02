#![cfg_attr(windows, windows_subsystem = "windows")] // kein Konsolenfenster unter Windows

use tacita_app::app::TacitaApp;
use tacita_app::start;

fn main() {
    start::install_panic_hook();
    // Ohne Wächter nur, wenn ausdrücklich gewünscht (Entwicklung) oder wenn wir selbst das Fenster sind
    if !start::is_window_process() && std::env::var("TACITA_OHNE_WAECHTER").is_err() {
        std::process::exit(start::guard());
    }
    // Für den Selbsttest: harter Absturz wie in einem Grafiktreiber (kein panic, keine Meldung möglich)
    if std::env::var("TACITA_TEST_ABSTURZ").ok() == std::env::var(start::FENSTER).ok() && start::is_window_process() {
        std::process::abort();
    }
    let glow = start::wants_glow();
    start::log(&format!("Start {} mit {}", env!("CARGO_PKG_VERSION"), if glow { "OpenGL" } else { "wgpu" }));
    let options = eframe::NativeOptions {
        renderer: if glow { eframe::Renderer::Glow } else { eframe::Renderer::Wgpu },
        viewport: egui::ViewportBuilder::default()
            .with_title("Tacita")
            .with_inner_size([1440.0, 920.0])
            .with_min_inner_size([960.0, 640.0])
            .with_icon(eframe::icon_data::from_png_bytes(include_bytes!("../assets/tacita.png")).unwrap_or_default()),
        ..Default::default()
    };
    let result = eframe::run_native("Tacita", options, Box::new(|cc| {
        start::mark_window_open();
        start::log(&graphics_info(cc));
        Ok(Box::new(TacitaApp::new(&cc.egui_ctx)))
    }));
    if let Err(e) = result {
        let msg = format!("Grafikausgabe: {e}");
        start::log(&msg);
        if !start::is_window_process() && !start::retry_with_glow(&msg) {
            start::show_error(&format!("Tacita konnte kein Fenster öffnen. {msg}"));
        }
        std::process::exit(2);
    }
    start::log("Beendet");
}

/// Welcher Grafikadapter wirklich rendert. Zeigt im Protokoll, ob Software-Rendering (WARP, llvmpipe) läuft.
fn graphics_info(cc: &eframe::CreationContext) -> String {
    if let Some(rs) = &cc.wgpu_render_state {
        let i = rs.adapter.get_info();
        return format!("Grafik: wgpu {:?} auf {} ({:?}, Treiber {} {})",
                       i.backend, i.name, i.device_type, i.driver, i.driver_info);
    }
    if let Some(gl) = &cc.gl {
        use eframe::glow::HasContext;
        let (renderer, version) = unsafe {
            (gl.get_parameter_string(eframe::glow::RENDERER), gl.get_parameter_string(eframe::glow::VERSION))
        };
        return format!("Grafik: OpenGL auf {renderer} ({version})");
    }
    "Grafik: unbekannt".into()
}
