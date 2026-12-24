/// Panneau Claude, compilé une fois pour toutes les applis (src/assistant.rs).
fn main() {
    let reglages = slint_build::CompilerConfiguration::new().with_style("fluent-dark".into());
    slint_build::compile_with_config("ui/panneau-claude.slint", reglages).unwrap();
}
