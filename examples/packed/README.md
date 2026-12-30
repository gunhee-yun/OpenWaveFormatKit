# OWPK: packed values across chunks

An invented format for practising the analysis skill where a size formula does not close. `gen_packed.py` plays the original
tool; its source gives the answer, so an agent being tried out must not read it.
This generator is part of the kit, not an original tool, so the agent may run it.

How the skill leads through it:

| Where the agent stands | What it does here | What it sees |
|---|---|---|
| `waveform-format-analysis` step 3 (Experiments) | `--signals 1 --value 1365` with `--points 1`, `2`, `3`, `8`; then `--points 1000`, `--signals 40`, `--compress` | 8 points add 12 bytes: 1.5 bytes a point. No fixed width fits |
| `waveform-format-analysis` step 6 (Stuck), "size formula does not close" | search 1365 at any bit offset in both bit orders | found every 12 bits, least significant bit first |
| Same section, chunks | decode the 1000-point file | good up to byte 47 of the data, then wrong: a value is cut there and 2 length bytes sit inside the stream. Join the payloads first |
| Same section, codecs | the `--compress` file | the search finds nothing; zlib opens a stream in each chunk |
| Table "Incomplete files" | `--unfinished` | no empty chunk at the end: refuse |
| Spec section 6, template `owv_signal_info` | the point count is nowhere | count = joined payload bits // (12 x signals), found by walking the chunks |
| Template `short_name` | `--long-name` | the long signal is listed as `prefix~index` |
