# What programs printed

What nvidia-smi, modprobe and the kernel printed on the user's computer, with dates; the fake programs and the tests' data print the same.

## nvidia-smi

- status's query (Nov 22, the link locked, the driver loaded): a header, `pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]`, then `4, 4, P8, 180 MHz, 405 MHz, 4.79 W`.
- Right after the driver's load the GPU is in P0: `4, 4, P0, 2565 MHz, 14001 MHz, 15.26 W` (Dec 5).
- The driver's list of supported clocks (Dec 3, the link locked), `nvidia-smi --query-supported-clocks=memory,graphics --format=csv`: a header, `memory [MHz], graphics [MHz]`, then 1,651 pairs such as `405 MHz, 180 MHz`: the memory clocks 14001, 13801, 7001 and 810 MHz, each with 389 graphics clocks from 3090 down to 180 MHz, then 405 MHz with 95, from 885 down to 180 MHz.
- It is `tests/fakesystem/supported-clocks.csv`, 31,157 bytes; as `clock` asks for it, without the header and the units, 17,920 bytes.
- The lowest pair is the last line, 405 MHz and 180 MHz, the clocks the GPU idles at, so an idle GPU can't show that the clock lock holds.
- `clock`'s own query (Dec 4): `nvidia-smi -i 0000:03:00.0 --query-supported-clocks=memory,graphics --format=csv,noheader,nounits | tail -n 3` printed `405, 195`, `405, 187` and `405, 180`: nvidia-smi takes the GPU's address with a four-digit domain, and `nounits` drops the units and keeps the comma and its space.
- `clock --lock low` (Dec 4): `Memory clocks set to "(memClkMin 405, memClkMax 405)" for GPU 00000000:03:00.0` and `All done.`, then `GPU clocks set to "(gpuClkMin 180, gpuClkMax 180)" for GPU 00000000:03:00.0` and `All done.`; so the RTX 5060 Ti takes `-lmc`, with no "Treating as warning".
- `clock --unlock` (Dec 4): `All done.` for `-rmc` and for `-rgc`.

## modprobe and the driver's softdeps

- The driver 620 (Nov 28, the same on Dec 19): `modules.softdep` has `softdep nvidia pre: ecdh_generic ecdsa_generic hmac x509_key_parser drbg jitterentropy_rng ghash_ce aesni_intel aes gcm ctr ghash`, and `modinfo -F softdep` the same; nvidia-utils.conf, 620's and 615's from the package cache, `softdep nvidia post: nvidia-uvm nvidia-drm`.
- With the block file alone (Nov 28), `modprobe --show-depends nvidia`, as the user, printed nvidia.ko's softdep (six builtin crypto modules, gf128mul, aesni-intel, padlock-aes, gcm, builtin ctr), then `insmod …/extramodules/nvidia.ko.zst NVreg_TemporaryFilePath=/var/tmp`; for nvidia_drm, the DRM modules it needs, the same, then `install /bin/false` twice.
- So in the boot of Nov 28 the driver loaded on its own, 12.6 s after boot, as the login screen started, with the boot blacklist on the command line: `status` said both blocks were in place and the driver loaded, the link at Gen1 with autonomous speed changes on, and ran no nvidia-smi; the lock, which didn't ask modprobe about the block that day, stopped with `TXT_LOCK_LOADED`; now it would stop with `TXT_LOCK_LOADED_GOT_PAST`.
- With the softdep file too (Nov 28, `modprobe -C`, then the real configuration): nvidia gave `install /bin/false NVreg_TemporaryFilePath=/var/tmp`, nvidia_drm the DRM modules, then three install lines, and nvidia_uvm two install lines.
- On Dec 19, `install /bin/false` for each of the four (with `NVreg_TemporaryFilePath=/var/tmp`, from nvidia-utils.conf), after only modules that aren't NVIDIA's (wmi and video for nvidia_modeset; those, cec, drm_display_helper, ttm and drm_ttm_helper for nvidia_drm).

## The kernel log

The driver loads without an error; "Cannot find any crtc or sizes" only says no monitor is on the eGPU (Nov 28).
