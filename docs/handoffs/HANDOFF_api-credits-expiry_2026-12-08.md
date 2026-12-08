# Codex API credits expiry and Claude account wrap-up

- [PR 77](https://github.com/frdminc/aiuse/pull/77) merged the Claude account onboarding instructions and PTY login helper. The Pro account stays disabled in automatic `cswap` rotation; the Max account remains the default.
- The CodexBar OpenAI API credits balance and its OpenAI organization PAYG spend are separate meters. The first counts remaining credits down; the second counts organization spending up.
- A configured `[credits.codex] expires_at` reached the fresh JSON snapshot, but an empty credit balance was classified as a percentage clock in the matrix. The matrix now keeps the expiry as a credit note: `↓ 0 credits · expires in …`. Without a usable expiry, it continues to say `prepaid (no reset)`.
- Verification: 25 focused report-layout tests passed; `mypy` passed on both changed Python files. Working-tree `watch --once` showed the expiry note and the separate PAYG row. Normal text output showed the expiry note (exit 2 due to active alerts); `--json` exited 0 and retained the future expiry.
- Upstream `cswap login` terminal issue: [realiti4/claude-swap#671](https://github.com/realiti4/claude-swap/issues/671), now closed.
