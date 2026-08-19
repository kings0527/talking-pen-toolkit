# Cross-Brand OID Compatibility

## Contents

1. Compatibility layers
2. Why visible labels are unsafe
3. Read-code procedure
4. Decision table
5. Control-code collisions

## 1. Compatibility layers

Treat compatibility as four independent layers:

1. **Optical generation**: OID2/OID3/etc. dot geometry and print quality.
2. **Raw numeric OID**: the number decoded by the sensor.
3. **Firmware routing class**: global control, selector, content, recording, or other mode.
4. **Package mapping**: installed file and index that handle the decoded number.

Success at one layer says nothing conclusive about later layers.

## 2. Why visible labels are unsafe

A printed `005` is a vendor-local catalog number. In the reproduced Xiaodaren route formulas, smart label 005 maps to decimal `65235`, while ordinary label 005 maps to `56005`. Another ecosystem, including a Beiling sticker set, may assign a different raw number or control class to its own `005`.

Therefore, never build a candidate from the visible label alone. A pen speaking a prompt when a foreign sticker is tapped shows that some optical value was decoded; it does not establish numeric equivalence with the local label.

## 3. Read-code procedure

1. Enter the current pen's raw/read-code mode.
2. Tap the foreign sticker.
3. Record the spoken decimal value exactly.
4. Tap a known local selector as a control.
5. Run:

```bash
python3 scripts/oid_code.py classify RAW_OID --visible-label 5
```

If the foreign sticker itself exits read-code mode, classify it as a firmware control-code collision. Use a different reader or high-resolution OID decoder to recover its numeric value.

## 4. Decision table

| Result | Action |
|---|---|
| Raw value exactly matches expected smart code | Bind the standard DAS slot and test |
| Raw value exactly matches expected ordinary code | Use DAR/ordinary semantics |
| Raw value is decoded but matches neither | Preserve as a foreign OID; investigate cover alias or an experimental mapping |
| No raw value and no response | Check OID generation and sensor support |
| Mode toggles | Treat as global control before package lookup |

## 5. Control-code collisions

Firmware often handles mode-control OIDs before the active package. A package index edit will not override that precedence. Practical remedies are:

- cover the physical region with a known local selector OID;
- reprint that region with a safe content OID and map it to the intended audio;
- use firmware with a compatible control map.

Keep the working package unchanged while testing overlays or aliases.
