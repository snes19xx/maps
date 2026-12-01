# Zelda maps

Toronto (and a bit of BC) drawn in the style of Zelda maps. I've been playing a lot of the Ocarina of Time remake on the Switch 2 and I've been wanting to try making these for ages.

| Script           | Map                                                 |
| ---------------- | --------------------------------------------------- |
| `overworld.py`   | Whole city as an OoT field map                      |
| `transit.py`     | GO, UP, subway, LRT and streetcars on the overworld |
| `downtown.py`    | Downtown as an OoT town map                         |
| `campus.py`      | U of T St. George campus with building codes        |
| `campus_botw.py` | Campus as a Sheikah Slate map and 2.5D dioramas     |
| `sunshine.py`    | Sunshine Coast and Howe Sound                       |

Run from `src/`, with an optional resolution in metres per pixel:

```
python overworld.py 20
```

Data and output paths are set at the top of `zelda_common.py`.
