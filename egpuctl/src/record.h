// record.h - the lock record, /run/egpuctl/state.json: what the last run in this boot that
// started the lock did, for status and egpuctl-tray, or since step 20 the last unlock. run
// writes it at its end, success or failure, once it has got to step 1; a run that stops in its
// checks changed nothing and leaves the record as it was. status reads it and checks that its
// lock still applies. /run is emptied at every boot, so a record is always of this boot.
//
// It is one JSON object on one line, as json.c writes it, owned by root and readable by all:
//
//   {"v":1,"version":"1.0.0-dev","time":1795432251,"uptime":754,"gpu":"0000:03:00.0",
//    "inode":9813,"port":"0000:02:00.0","gen":4,"clocks":"none","ok":true,"code":"done",
//    "text":"Setup finished: Gen4 lock, clocks=none","port_lnkctl2":36,"gpu_lnkctl2":36}
//
//   v, version       the interface version, and egpuctl's
//   time, uptime     when the run ended: Unix time, for the tray; seconds since boot, for status
//   gpu, inode       the GPU, and the inode number of its sysfs folder, which a replug changes
//   port             the port above the GPU, which the lock sets too
//   gen, clocks      the run's GEN and CLOCKS
//   ok, code, text   the run's result, as its result line gives it
//   port_lnkctl2,    Link Control 2 of the port and of the GPU, as the run wrote it
//   gpu_lnkctl2
//
// gpu, inode and port are there once the run has found the GPU; port_lnkctl2 and gpu_lnkctl2
// once it has written the lock. A run that succeeded has them all.
//
// Since step 20 link --unlock writes it too, once it has unlocked the link, with "action" in
// place of gen and clocks; one that fails leaves the record as it was:
//
//   {"v":1,"version":"1.0.0-dev","time":1795433400,"uptime":1903,"gpu":"0000:03:00.0",
//    "inode":9813,"port":"0000:02:00.0","action":"unlock","ok":true,"code":"done",
//    "text":"Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0",
//    "port_lnkctl2":4,"gpu_lnkctl2":5}
//
//   action           "unlock"; "lock", or none, for the lock's record, which has gen and clocks
//   port_lnkctl2,    Link Control 2 as the unlock wrote it
//   gpu_lnkctl2
//
// An unlock's record has every member but gen and clocks, and ok: only one that succeeded writes
// it.
//
// Since step 19 the clock record, /run/egpuctl/clocks.json, is the same for the clock command:
// what the last clock --lock or clock --unlock in this boot set. clock writes it at its end,
// success or failure, once it has asked nvidia-smi to change a clock; one that stops before, in
// its checks or on the driver's list, changed nothing and leaves the record as it was:
//
//   {"v":1,"version":"1.0.0-dev","time":1795433115,"uptime":1618,"gpu":"0000:03:00.0",
//    "inode":9813,"clocks":"low","memory":405,"graphics":180,"ok":true,"code":"done",
//    "text":"Clocks locked low: memory 405 MHz, graphics 180 MHz"}
//
//   v, version, time,   as in the lock record, for the clock command
//   uptime, gpu, inode
//   clocks              its CLOCKS: "low", or "none" for clock --lock none and clock --unlock
//   memory, graphics    for low, and only for low: the clocks it locked, or was to lock, in MHz
//   ok, code, text      its result, as its result line gives it

#ifndef EGPUCTL_RECORD_H
#define EGPUCTL_RECORD_H

#include <stdint.h>

#include "args.h"   // PCI_ADDRESS_SIZE
#include "json.h"   // JSON_STRING_SIZE
#include "pcie.h"   // PCIE_TEXT_SIZE

constexpr char RECORD_FILE[] = "/run/egpuctl/state.json";
constexpr char CLOCK_RECORD_FILE[] = "/run/egpuctl/clocks.json";

// The longest version, clocks and code kept, each with its NUL
constexpr size_t RECORD_WORD_SIZE = 32;

struct record {
    char version[RECORD_WORD_SIZE];
    long long time;
    long long uptime;
    bool has_gpu;                    // gpu, inode and port are there
    char gpu[PCI_ADDRESS_SIZE];
    long long inode;
    char port[PCI_ADDRESS_SIZE];
    bool unlock;                     // a record of link --unlock, which has no gen and clocks
    unsigned gen;
    char clocks[RECORD_WORD_SIZE];
    bool ok;
    char code[RECORD_WORD_SIZE];
    char text[JSON_STRING_SIZE];     // every control code in it but the line break is a '?'
    bool has_lnkctl2;                // port_lnkctl2 and gpu_lnkctl2 are there
    uint32_t port_lnkctl2;
    uint32_t gpu_lnkctl2;
};

enum record_status {
    RECORD_MISSING,      // there is none: no run in this boot recorded one
    RECORD_UNREADABLE,   // a file that isn't a record this egpuctl reads
    RECORD_READ,
};

// Reads RECORD_FILE into RECORD. Only a regular file is read, not a link.
[[nodiscard]] enum record_status record_read(struct record *record);

// Reads TEXT, a record's line, into RECORD. False if it isn't one: every member listed above
// must be there when it must, of its type and in its range, and only once. Members it doesn't
// know are passed over, so a later egpuctl with the same interface can add some.
[[nodiscard]] bool record_parse(const char *text, struct record *record);

// RECORD as its line, into JSON: the members in the order above, with "v" this egpuctl's
// interface version, those of has_gpu and has_lnkctl2 only if they are set, and for an unlock
// "action" in place of gen and clocks. False if it doesn't fit, which no record does: even a
// text made only of escapes fits a line.
[[nodiscard]] bool record_format(const struct record *record, struct json *json);

// Writes RECORD as RECORD_FILE, whole (S6): its line and a line break, root's and readable by
// all. Only for the run lock's holder (runlock.h), which has made its folder. 0, or an error
// number.
[[nodiscard]] int record_write(const struct record *record);

// Whether the lock that a run that succeeded recorded still applies
enum record_verdict {
    RECORD_APPLIES,           // the same GPU, and Link Control 2 holds what the run wrote
    RECORD_GPU_CHANGED,       // the GPU went away, or came back with a new sysfs inode
    RECORD_LNKCTL2_CHANGED,   // the same GPU, but Link Control 2 of the port or the GPU no
                              // longer holds the lock: a reset, or the driver changed it
};

// Checks RECORD, of a lock that succeeded, against the GPU and the registers now: the GPU's
// sysfs inode, then Link Control 2 of the port and the GPU under the lock's mask. For
// RECORD_LNKCTL2_CHANGED, *DEVICE is the record's port or GPU, and NOW what its Link Control 2
// holds now, in v4's words.
[[nodiscard]] enum record_verdict record_applies(const struct record *record,
                                                 const char **device,
                                                 char now[static PCIE_TEXT_SIZE]);

// The inode number of the sysfs folder of the device at ADDRESS, as the record keeps it for the
// GPU. False if there is no such device.
[[nodiscard]] bool record_inode(const char address[static PCI_ADDRESS_SIZE], long long *inode);

// ---- the clock record (since step 19)

struct clock_record {
    char version[RECORD_WORD_SIZE];
    long long time;
    long long uptime;
    char gpu[PCI_ADDRESS_SIZE];
    long long inode;
    char clocks[RECORD_WORD_SIZE];
    unsigned memory;                 // in MHz, for low; 0 for none
    unsigned graphics;
    bool ok;
    char code[RECORD_WORD_SIZE];
    char text[JSON_STRING_SIZE];     // every control code in it but the line break is a '?'
};

// As record_read(), record_parse(), record_format() and record_write(), for the clock record:
// every member there, of its type and in its range, and only once; memory and graphics exactly
// when clocks is "low", from 1 to NVIDIA_CLOCK_MAX; ok exactly when code is "done". Only the
// run lock's holder writes it.
[[nodiscard]] enum record_status clock_record_read(struct clock_record *record);
[[nodiscard]] bool clock_record_parse(const char *text, struct clock_record *record);
[[nodiscard]] bool clock_record_format(const struct clock_record *record, struct json *json);
[[nodiscard]] int clock_record_write(const struct clock_record *record);

#endif
