# The user's computer

What egpuctl runs on now; what it boots with is in `docs/hardware/boot-setup.md`, and what the tests and the fakes model of it in `docs/hardware/egpu-readings.md` and `docs/hardware/program-readings.md`.

- Model: ASUS Vivobook S 16 OLED (2025, model M5606WA, AMD Ryzen AI 9 HX 370).
- eGPU: a GIGABYTE AORUS RTX 5060 Ti AI BOX on USB4.
- System: Manjaro, KDE Plasma 6 on Wayland at 200% scale; kernel 7.4.0-rc7 (`linux74`), the NVIDIA open driver 620.85.02 (`linux74-nvidia-open` and `nvidia-utils`), kmod 34.4, all from the update of Dec 19.
- egpuctl: step 31's package, `1.0.0dev.r48.g2f1b6cb-1`, built by `./tools/package.sh` and installed with `sudo pacman -U` on Dec 19; on that day `pacman -Qkk` found no file altered.
- Graphics: the Radeon iGPU drives the desktop; games run on the eGPU through `prime-run`, or without it in the Heroic Games Launcher, which picks the eGPU itself; either way only once the lock has loaded the driver.
- Development: VS Code with Claude Code; GCC 16.2.1, CMake 4.4.4, Ninja 1.13.2 and clangd 23.1.1.
- supergfxd: ASUS's GPU switching, which fights over the eGPU, so `status` and the lock warn when it is enabled or running; its state here is in `docs/hardware/boot-setup.md`.
- The box: the user shuts down before unplugging it; sleep with the eGPU attached is untested.
