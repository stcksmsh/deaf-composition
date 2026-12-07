//! Dumps every built-in kabl module's ports and params as JSON, one module per line.
//! Not built here: copy it into a throwaway kabl worktree at the pinned commit as
//! `crates/engine/examples/dump_module_info.rs` and run
//!
//!     cargo run -p kabl-engine --example dump_module_info > modules.jsonl
//!     python3 -m composer.patch.tools.import_module_info modules.jsonl <kabl commit>
//!
//! which rewrites composer/patch/data/modules.json.

fn main() {
    for info in kabl_modules::registry::all_infos() {
        let ports: Vec<String> = info
            .ports
            .iter()
            .map(|p| {
                format!(
                    "{{\"name\":{:?},\"type\":\"{:?}\",\"dir\":\"{:?}\",\"width\":{}}}",
                    p.name, p.port_type, p.direction, p.width
                )
            })
            .collect();
        let params: Vec<String> = info
            .params
            .iter()
            .map(|p| {
                format!(
                    "{{\"name\":{:?},\"min\":{:?},\"max\":{:?},\"default\":{:?},\"unit\":{:?},\"taper\":\"{:?}\"}}",
                    p.name, p.min, p.max, p.default, p.unit, p.taper
                )
            })
            .collect();
        println!(
            "{{\"kind\":{:?},\"ports\":[{}],\"params\":[{}]}}",
            info.kind,
            ports.join(","),
            params.join(",")
        );
    }
}
