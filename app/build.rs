// Programmsymbol und Versionsinfo in die Windows-Exe einbetten
fn main() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("assets/tacita.ico");
        res.set("ProductName", "Tacita");
        res.set("FileDescription", "Tacita – lokale Schwärzung medizinischer Dokumente");
        res.compile().expect("Windows-Ressourcen");
    }
}
