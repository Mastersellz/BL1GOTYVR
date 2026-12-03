# Source-bound regression baselines

These small snapshots make the preservation tests independent of local game
folders and temporary working copies.

- `manual_only/`: the two input files and SDK backend used to compare non-launcher
  input and grenade logic outside the reviewed manual reload guards.
- `launcher_0_5_7_5_files.json`: file inventory and text SHA256 values for the
  user-accepted launcher source `091b6b126add`. Text normalization removes an
  optional UTF-8 BOM and converts CRLF to LF for reproducibility across Git
  checkouts; it does not normalize code or whitespace within lines.
- `../world-center-review.json`: reversible, hash-bound changes from that launcher
  baseline to the stable-world implementation. Tests recover the original source
  hashes instead of trusting an unrestricted exception.

No game installation, logs, live process access or binaries are needed to run these
comparisons. Regenerating a review requires an explicitly supplied baseline root;
normal tests never regenerate their expected results.
