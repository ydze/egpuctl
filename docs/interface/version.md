# The interface's number

How the helper and the tray make sure they speak the same interface: the command line, the exit codes, the JSON lines and the records.

- It is 1, `EGPUCTL_INTERFACE_VERSION` in the top `CMakeLists.txt` (`docs/build/cmake.md`), and every JSON line and record carries it as `v`.
- It stays 1 though the command line changed, as no tray used the old one.
- Every other change only adds, and nothing that was there changed: the commands `clock` and `link --unlock`, the clock record, the member `clock` and the state `unlocked` of status's JSON, `"action":"unlock"` in the lock record, where a record without it still reads as before, and new result codes.
- `egpuctl version` prints the program's version and the interface's number, `TXT_VERSION`; `version --json` gives both as members of its result line, `text` left out:

```
{"v":1,"event":"result","ok":true,"code":"done","text":"...","version":"1.0.0-dev","interface":1}
```

- The tray checks the number at start and refuses to run the helper on a mismatch (`docs/interface/calling.md`).
- Both programs ship in one package, so a mismatch can only happen mid-update.
