# python_Meijer

A Python front end to Meijer.

Very much under development.

## Capture a mitmproxy log and extract a token

Interactive login from this package is unreliable. Capture traffic from the Meijer
app, then point `meijer` at the log.

1. Install this package in a venv (`pip install -e .`) and have `mitmproxy` available
   (`pip install mitmproxy` in the same venv, or a system install).

2. Start a capture. This writes a flow file under `logs/`:

   ```bash
   make log
   ```

   HTTP proxy is `0.0.0.0:8080`. The mitmweb UI is `http://localhost:8081`.

3. On your phone, set the Wi‑Fi HTTP proxy to this machine’s LAN IP, port `8080`.
   Open `http://mitm.it`, install the mitmproxy CA, and trust it.

4. In the Meijer app:
   - **Full login** (refreshable tokens): sign out, then sign back in.
   - **Token only**: just use the app enough to hit the API.

5. Stop the capture (`Ctrl+C`).

6. Point `meijer` at the log:

   ```bash
   # newest logs/meijer_mitm_*.log, pick the best tokens it can find
   meijer auth log

   # or a specific file
   meijer auth log --log-file logs/meijer_mitm_YYYYMMDD_HHMMSS.log

   # complete OAuth2 login from the log
   meijer auth log --mode full --log-file logs/meijer_mitm_YYYYMMDD_HHMMSS.log

   # latest bearer token only (no refresh)
   meijer auth log --mode quick --log-file logs/meijer_mitm_YYYYMMDD_HHMMSS.log
   ```

Tokens land in the Meijer config dir (`~/.config/meijer/auth.json` on Linux).
Check with `meijer auth status`.

## Defrag

`meijer list defrag` is for optimizing a shopping trip. Each list item is
looked up at the store, given an aisle/shelf prefix (for example `B8:S24`),
and the list is rewritten in aisle order so you walk the store once instead
of criss-crossing. Checked-off items keep their completion status.

```
$ meijer list defrag

📋 Shopping List (20 items)
                            Shopping List (20 items)                            
┏━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┓
┃ #  ┃ Status ┃ Item                                                     ┃ Qty ┃
┡━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━┩
│ 1  │ ⏳     │ Avocado, extra large                                     │ 1   │
│ 2  │ ⏳     │ frozen breaded chicken patties                           │ 1   │
│ 3  │ ⏳     │ tater tots                                               │ 1   │
│ 4  │ ⏳     │ popcorn2                                                 │ 1   │
│ 5  │ ⏳     │ Malt O Meal Frosted Mini Spooners 36 oz Bag              │ 1   │
│ 6  │ ⏳     │ Goldfish Colors Cheddar Cheese Crackers, 6.6 Oz Bag      │ 1   │
│ 7  │ ⏳     │ Goldfish Flavor Blasted Xtra Cheddar Cheese Crackers,    │ 1   │
│    │        │ 6.6 Oz Bag                                               │     │
│ 8  │ ⏳     │ Kellogg's Frosted Mini Wheats Breakfast Cereal,          │ 1   │
│    │        │ Blueberry, 13.3oz, 1 Box                                 │     │
│ 9  │ ⏳     │ Kellogg's Frosted Mini-Wheats Breakfast Cereal,          │ 1   │
│    │        │ Original, 16oz, 1 Box                                    │     │
│ 10 │ ⏳     │ Kellogg's Crispix Breakfast Cereal, Original, 9.6oz Box, │ 1   │
│    │        │ 1 Box                                                    │     │
│ 11 │ ⏳     │ pizza sauce jar                                          │ 1   │
│ 12 │ ⏳     │ english muffins                                          │ 1   │
│ 13 │ ⏳     │ butter                                                   │ 1   │
│ 14 │ ⏳     │ creamer                                                  │ 1   │
│ 15 │ ⏳     │ milk 2%                                                  │ 1   │
│ 16 │ ⏳     │ Meijer Maximum Strength Sensitive Toothpaste, 4 oz       │ 1   │
│ 17 │ ⏳     │ Meijer mouthwash                                         │ 1   │
│ 18 │ ✅     │ cheese sticks                                            │ 1   │
│ 19 │ ✅     │ Land O Lakes Extra Creamy Butter, 1lb                    │ 1   │
│ 20 │ ✅     │ Mission Tortilla Soft Taco 20ct 35oz                     │ 1   │
└────┴────────┴──────────────────────────────────────────────────────────┴─────┘

🔧 Starting shopping list defrag...
🔧 Starting shopping list defrag...: 100%|██████████| 20/20 [00:03<00:00,  7.18item/s]
WARNING: ⚠️  Bulk clear failed with status 404, falling back to individual deletion...
🔧 Starting shopping list defrag...: 40item [00:14,  2.77item/s]


📋 Shopping List (20 items)
                            Shopping List (20 items)                            
┏━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┓
┃ #  ┃ Status ┃ Item                                                     ┃ Qty ┃
┡━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━┩
│ 1  │ ⏳     │ F5:S24 | Meijer mouthwash {Meijer Antiseptic Blue Mint   │ 1   │
│    │        │ Mouthwash, 50.7 oz}                                      │     │
│ 2  │ ⏳     │ F5:S6 | Meijer Maximum Strength Sensitive Toothpaste, 4  │ 1   │
│    │        │ oz {Meijer Maximum Strength Sensitive                    │     │
│ 3  │ ⏳     │ B14:S61 | creamer {natural bliss Sweet Cream Flavored    │ 1   │
│    │        │ Creamer, Gluten Free Creamer, Iced, Hot Co...}           │     │
│ 4  │ ⏳     │ B14:S45 | milk 2% {Meijer 2% Reduced Fat Milk, Gallon}   │ 1   │
│ 5  │ ⏳     │ B13:S48 | butter {Meijer Salted Butter Sticks, 4 Count}  │ 1   │
│ 6  │ ⏳     │ B13:S31 | english muffins {Thomas' English Muffins       │ 1   │
│    │        │ Original, 6 Count}                                       │     │
│ 7  │ ⏳     │ B11:S34 | pizza sauce jar {Meijer Pizza Sauce, 14 oz}    │ 1   │
│ 8  │ ⏳     │ B8:S42 | Malt O Meal Frosted Mini Spooners 36 oz Bag     │ 1   │
│    │        │ {Malt O Meal Frosted Mini Spooners 36 oz Bag}            │     │
│ 9  │ ⏳     │ B8:S27 | Goldfish Flavor Blasted Xtra Cheddar Cheese     │ 1   │
│    │        │ Crackers, 6.6 Oz Bag {Goldfish Flavor Blasted            │     │
│ 10 │ ⏳     │ B8:S27 | Goldfish Colors Cheddar Cheese Crackers, 6.6 Oz │ 1   │
│    │        │ Bag {Goldfish Colors Cheddar Cheese                      │     │
│ 11 │ ⏳     │ B8:S26 | Kellogg's Frosted Mini Wheats Breakfast Cereal, │ 1   │
│    │        │ Blueberry, 13.3oz, 1 Box {Kellogg's Frosted              │     │
│ 12 │ ⏳     │ B8:S24 | Kellogg's Frosted Mini-Wheats Breakfast Cereal, │ 1   │
│    │        │ Original, 16oz, 1 Box {Kellogg's Frosted                 │     │
│ 13 │ ⏳     │ B8:S14 | Kellogg's Crispix Breakfast Cereal, Original,   │ 1   │
│    │        │ 9.6oz Box, 1 Box {Kellogg's Crispix Breakfast            │     │
│ 14 │ ⏳     │ B7:S24 | popcorn2 {Orville Redenbacher's Movie Theater   │ 1   │
│    │        │ Butter Flavored Microwave Popcorn, 3.29 o...}            │     │
│ 15 │ ⏳     │ B2:S59 | frozen breaded chicken patties {Meijer Chicken  │ 1   │
│    │        │ Patties, 26 oz}                                          │     │
│ 16 │ ⏳     │ B2:S25 | tater tots {Ore-Ida Golden Tater Tots Seasoned  │ 1   │
│    │        │ Shredded Frozen Potatoes, 32 oz Bag}                     │     │
│ 17 │ ⏳     │ A3:S2 | Avocado, extra large {Avocado, extra large}      │ 1   │
│ 18 │ ✅     │ B14:S13 | cheese sticks {Meijer Mozzarella String        │ 1   │
│    │        │ Cheese, 12 oz}                                           │     │
│ 19 │ ✅     │ B13:S48 | Land O Lakes Extra Creamy Butter, 1lb {Land O  │ 1   │
│    │        │ Lakes Extra Creamy Butter, 1lb}                          │     │
│ 20 │ ✅     │ B10:S42 | Mission Tortilla Soft Taco 20ct 35oz {Mission  │ 1   │
│    │        │ Tortilla Soft Taco 20ct 35oz}                            │     │
└────┴────────┴──────────────────────────────────────────────────────────┴─────┘
```

### Encoded location records

Defrag does **not** persist aisle data in a separate shopping-list field.
The Meijer list item only has `itemDescription`, so a successful lookup is
serialized into that string as a location record the next run can parse
without another product search:

```
{aisle}:S{section} | {colloquial} {{{matched_title}}}
```

Example: `B9:S23 | Oreos {Oreos Double Stuf}`

| Field | Role |
| --- | --- |
| `aisle` | Store aisle code (`B9`, `A14`, `F5`) |
| `section` | Shelf/section number after `:S` |
| `colloquial` | Original typed name; reused as the search query |
| `matched_title` | Optional first catalog hit |

Incremental defrag (TUI/GUI **`f`**, CLI default) product-searches only names
that do **not** already have that aisle prefix. If a list is half-encoded
and you add five items, the next **`f`** costs five lookups, not twenty.
TUI/GUI **`F`** (CLI `--full`) re-searches every item. **`g`** strips encoding
from the selected item and moves it to the top; **`G`** strips the whole
list. Encoded aisle data stays in memory, so **`f`** restores prefixes
without another product search. The TUI and GUI never write the list until
**`s`** / **Save**, which persists the displayed order and names.

The wxPython GUI is the same session as the TUI, with buttons for each of
those keys. Click column headers (**Done**, **Location**, **Item**, **Qty**,
**Match**) to sort by that data instead of walking the list with the keyboard.

```bash
venv/bin/pip install 'meijer-cli[gui]'   # needs GTK 3 on Linux
meijer list gui
# or: meijer-gui
```

Canonical parse (also `meijer.shopping_list.DEFRAG_ENCODED_NAME_RE`):

```python
import re
from meijer.shopping_list import DEFRAG_ENCODED_NAME_RE, parse_defrag_item_name

# ^(?P<aisle>[A-Za-z]\d+)(?::S(?P<section>\d+))?\s*\|\s*(?P<colloquial>.*?)(?:\s*\{(?P<match>[^{}]*)\})?\s*$
m = DEFRAG_ENCODED_NAME_RE.match("B9:S23 | Oreos {Oreos Double Stuf}")
assert m.group("aisle") == "B9"
assert m.group("section") == "23"
assert m.group("colloquial") == "Oreos"
assert m.group("match") == "Oreos Double Stuf"

parsed = parse_defrag_item_name("B8:S24 | popcorn2 {Orville...}")
# {'aisle': 'B8', 'section': '24', 'colloquial': 'popcorn2', 'match': 'Orville...'}
```

Plain names (`bananas`) do not match; those are the N items incremental
defrag still looks up.
