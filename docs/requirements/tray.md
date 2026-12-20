# Tray requirements (T)

T1 to T3: how egpuctl-tray, which runs as the user, keeps to its side of the split by privilege (`docs/architecture.md`), and what checks each.

| ID | Requirement | Checked by |
| --- | --- | --- |
| T1 | The tray refuses to run as root | Test |
| T2 | The tray starts the helper only by absolute path, with fixed arguments, and as root only through pkexec; `version`, which needs no root, runs as the user | Review |
| T3 | The tray writes only in the user's home folder: its settings and its autostart entry | Review |
