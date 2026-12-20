# The preflight

`host_preflight()` (`host.c`), the first thing `status`, `link`, `clock` and `system` do:

- Root: unless the effective user is root, `TXT_PREFLIGHT_NOT_ROOT` (`not-root`).
- Kernel lockdown, `[integrity]` or `[confidentiality]` in `/sys/kernel/security/lockdown`, which blocks PCI register writes: `TXT_PREFLIGHT_LOCKDOWN` (`lockdown`), for `status` too.
- A lockdown file that can't be read stops nothing, as a kernel without the lockdown module has none.
