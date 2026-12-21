impl exports::examples::greeting::api::Guest for Capsule {
    async fn run(which: u32) -> u32 {
        fresh();
        let text = "a".repeat(if which >= 10 { 49152 } else { 16 });
        let mode = which % 10;
        if mode == 0 {
            return digest(&text);
        }
        let target = if mode == 7 { "other" } else { "local-callee" };
        let call = || dispatch(target, "examples:callee/api@1.0.0", mode, &text);
        let value = call().await;
        if mode == 3 {
            value.wrapping_add(call().await)
        } else {
            value
        }
    }
}
