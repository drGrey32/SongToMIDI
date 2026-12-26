"""Every sound of each keyboard (keyboards.json.gz, from Yamaha's own lists; tools/keyboard_lists.py), and what kind of sound it is.

Yamaha gives a name and a number for each sound, but not how it sounds. The name says a lot: "SeventiesChorus" in the group "E.Guitar"
is a clean guitar with chorus. `kind_of` reads the name and the group and gives one of the kinds in library.py, or "" for a sound that
SongToMIDI does not choose by itself (a slide, a sound effect, two instruments together). `nearest` then finds the sounds of the
keyboard for the kinds that are nearest to the song.
"""
from __future__ import annotations

import functools
import gzip
import json
import re
from pathlib import Path

from . import library

LISTS = Path(__file__).with_name("keyboards.json.gz")
NEAREST = 5                    # so many sounds are "nearest to the song"
BEST = 5.5                     # a name in _BEST is better than a newer group and the usual number together
KIT_GROUP = "Drum kits"

# In each area of sounds, the first rule that fits counts: (words in the name, the kind). "" = never chosen by SongToMIDI.
_RULES: dict[str, list[tuple[str, str]]] = {
    "piano": [
        ("honky|saloon|ragtime", "honky"), ("cp ?80|electric ?grand|\\begrand", "egrand"),
        ("octave|comp ?&|vibes|toy|hit", ""), ("&|pad|syn|orchestra|strings|dream|sweep|stack", "pianostrings"), ("upright", "upright"), ("ambient|hall", "ambientpiano"),
        ("warm|mellow|ballad|soft|cocktail|dark|chillout", "mellowpiano"), ("bright|rock|pop|house|dance|midi", "brightpiano"), ("", "grand")],
    "epiano": [
        ("harpsi", "harpsichord"), ("wah.*clavi|clavi.*wah", "claviwah"), ("clavi", "clavi"),
        ("(dx|fm|tx|modern|digi).*(chorus|detun|sweet|ballad|warm|mellow|dream|midnight)", "dxchorus"), ("(dx|fm|tx).*(bright|sparkle|bell|dynamic)|tine|bell|crystal|sparkle", "dxbright"),
        ("dx|fm\\b|fm ?e|tx|modern|digi|venus|polar|star", "dx"), ("phase", "rhodesphaser"), ("trem|pan\\b", "rhodestremolo"), ("chorus|detun", "rhodeschorus"),
        ("drive|amp|dist|crunch|hard", "rhodesdrive"), ("vintage|wurl|60s", "wurli"), ("", "rhodes")],
    "organ": [
        ("bass|pedal|accomp|acmp|glocken|xylo|chrys|chime|harp|trombone|cello|cornet|clarinet|horn|violin|strings|kinura", ""), ("harmonium|reed ?org|puff", "reedorgan"),
        ("theat|tibia|home|cinema|seaside", "theatreorgan"), ("60s|combo|vox|continental|farf|itali|elec\\. ?org|itende|click|a ?go ?go", "comboorgan"),
        ("chapel|church|cathedral|hymn|gedackt|diapason|principal|claribel|reeds|jeu|anches|pleno|tutti|pipe|mixture|notre|flute|octave", "pipeorgan"),
        ("rock|purple|prog|dist|drive|amped|stadium", "rockorgan"), ("perc", "percorgan"), ("rotary|rotor|scanner|gospel|shout|all ?bars|full|cool|tremolo|swish", "rotaryorgan"),
        ("soft|mellow|ballad|whiter|white|even|hollow|curved|warm", "softorgan"), ("", "jazzorgan")],
    "accordion": [
        ("bass|accomp|steirische|clarinet|&", ""), ("harmonica|blues ?harp|modern ?harp", "harmonica"), ("musette", "musette"), ("bandoneon|tango", "bandoneon"),
        ("", "accordion")],
    "guitar": [
        ("mandolin", "mandolin"), ("ukulele", "ukulele"), ("banjo", "banjo"), ("sitar", "sitar"), ("koto", "koto"), ("shamisen", "shamisen"),
        ("bandolim|san ?xian|biwa|pinch|cavaco|tanbo|tan ?bo|resonator|dulcimer|turk|arab|persian|cuatro|caipira|requinto|bajo|s\\.art lite$|dx ?7|\\bfm\\b|oud|pipa|zither|hackbrett|qanoon|kanoun|bouzouki|charango|balalaika|saz|cumbus|tanbur|guitarron|baglama", ""),
        ("harmonic|slide|noise|strum|chicken|\\bsw$|&|octave|feedback|fx", ""), ("pedal ?steel|aloha|hawai|lap ?steel|island", "pedalsteel"),
        ("12 ?str|twelve|twin", "steel12"), ("(nylon|classic|spanish|flamenco).*mute", "nylonmute"),
        ("nylon|classical|spanish|flamenco|concert ?guitar|bossa|gypsy|latin ?guitar", "nylon"), ("(steel|folk|acoustic).*mute", "steelmute"),
        ("steel|folk|campfire|acoustic|country ?guitar|dreadnought", "steel"),
        ("(drive|dist|heavy|rock|lead).*wah|wah.*(drive|dist|lead)", "distortionwah"), ("wah", "cleanwah"), ("mute", "mutedguitar"), ("funk|cutting", "funkguitar"),
        ("heavy|metal|grunge|high ?gain|stack|punk|monster|power", "heavy"), ("dist|fuzz|hero|legend|shred", "distortion"),
        ("blues.*(lead|solo|drive)|bluesy|warm ?blues|bright ?blues", "blueslead"), ("overdrive|lead|solo|sustain|artist ?lead", "overdrive"),
        ("crunch|drive|rock|british|dirt|rough|tube|big ?amp|blues", "crunch"), ("jazz|semi|hollow|arch|mellow|smooth", "jazzguitar"), ("phase|flang", "cleanphaser"),
        ("trem|vibrato|surf", "cleantremolo"), ("delay|slap ?back|echo|shadow|oldies|sixties|spring|space", "cleandelay"), ("chorus|dx|detun|12", "cleanchorus"),
        ("warm|ballad|soft|finger", "cleanwarm"), ("", "clean")],
    "bass": [
        ("soft ?wood", "synthbass1"), ("organ|velocity ?master|\\bjs$|hit|octave|octbass|&", ""), ("fretless", "fretless"), ("slap|funk", "slapbass"), ("mute", "mutedbass"),
        ("acoustic|upright|contra|jazz|wood|double", "uprightbass"), ("pick|rock", "pickbass"), ("sub|sine|deep|drone|dub", "subbass"), ("dx|fm\\b|tx|metal|bleep|digi", "fmbass"),
        ("reso|acid|filter|wobble|transistor|techno|envelope|click|pluck|zap", "resobass"), ("square|pulse|pwm|ramp|hollow", "squarebass"),
        ("saw|unison|fat|big|dance|edm|house|80s|hard|mini|dark|attack|trance|punch|arnold", "sawbass"), ("syn|analog|seq|modern|mono|twenty", "synthbass1"),
        ("finger|electric|vintage|round|flat|solid|basic|fusion|ballad|ballroom|reggae|dyn|sustain|pop|bass", "fingerbass")],
    "strings": [
        ("strings ?low$", "cellos"), ("&|glocken|hit|orchestra|octave|kamanch|erhu|er ?hu|oud|kamanja|rebab|oct\\b|watariyat|crowd|noise", ""), ("pizz", "pizzicato"), ("trem", "tremolostrings"),
        ("spicc|stacc|marcato|short|sfz|sforz", "spiccato"), ("harp", "harp"), ("timpani", "timpani"), ("fiddle", "fiddle"),
        ("syn|analog|ober|80s|digi|vp|saw|tron|machine", "synthstrings1"), ("cellos|violas|celli", "cellos"), ("violins|vns|disco|quartet|chamber", "violins"),
        ("cello", "cello"), ("viola", "viola"), ("violin", "violin"), ("contrabass|basses|double ?bass", "contrabass"),
        ("warm|mellow|romance", "warmstrings"), ("slow|pad|lush|ballad|soft|theat|dream", "slowstrings"), ("", "strings")],
    "choir": [
        ("scat|shoo|do-?be|hey|wow|who|\\bsw$|\\bjs$|auto|beatbox|ba-|ya-|do-|adlib|daa|doo|baa|wah|accomp|effect", ""),
        ("syn|air|80s|digi|vp|breath|vocoder|robot|itopia", "synthvoice"), ("ooh|hmm|mmh|uuh|humm|humana", "choirooh"), ("", "choiraah")],
    "brass": [
        ("distort|&|pad|fall|doit|shake|cresc|swell|hit|sforz|sfz|alp|\\bsw$|\\bjs$|accent|didg", ""), ("(syn|analog|ober|80s|pwm|techno|jump).*(slow|soft|swell|mellow|horns)", "synthbrass2"),
        ("syn|analog|ober|80s|pwm|techno|digi|poly|velocity", "synthbrass1"), ("mute.*(section|swing|horns)", ""), ("mute", "mutedtrumpet"),
        ("trumpets|tpts|trombones|tbns|orch.*brass|symphon.*brass|brass ?band", "orchestrabrass"), ("french|orch.*horn|symphon.*horn|horn ?ens|mellow ?horns|stopped", "horn"),
        ("trumpet|cornet|fl[ue]+gel", "trumpet"), ("trombon", "trombone"), ("tuba|euphon|baritone ?horn|sousa", "tuba"), ("octave", "brassoctave"), ("", "brass")],
    "woodwind": [
        ("&|octave|fall|\\bjs$|flute ?(section|ens)|nay|di ?zi|sheng|kawala|zurna|quena|oja|suling|hichiriki|mizmar|double ?reeds|moonlight|ens\\b", ""), ("saxes|sax ?section|sax ?appeal|big ?band|section", "saxsection"),
        ("soprano", "sopranosax"), ("alto", "altosax"), ("bari", "baritonesax"), ("sax", "tenorsax"), ("english", "englishhorn"), ("oboe", "oboe"), ("bassoon|fagot", "bassoon"),
        ("clarinet", "clarinet"), ("piccolo", "piccolo"), ("pan ?pipe|pan ?flute", "panflute"), ("flute", "flute"), ("recorder", "recorder"), ("shaku", "shakuhachi"),
        ("whistle", "whistle"), ("ocarina", "ocarina"), ("bottle", "bottle"), ("bagpipe", "bagpipe"), ("", "")],
    "pad": [
        ("hit|noise|crowd|\\bsw$|seq|theme", ""), ("sweep|motion|shift|swell", "sweeppad"), ("atmos|aero|air", "atmosphere"), ("heaven|halo|angel|galaxy", "halopad"),
        ("glass|metal|digi|spectrum|sphere", "metalpad"), ("bell|crystal|sky", "crystal"), ("fantas|perc|harp", "fantasia"), ("bow", "bowedpad"), ("choir|voice|vox|breath|vocal", "voicepad"),
        ("bright|light|lite|trance", "brightness"), ("(saw|ober|80s|butter|dream|octave|med).*strings|strings|ensemble", "synthstrings2"), ("saw|fat|poly|pop|chord", "polysynth"),
        ("dark|night|goblin", "goblin"), ("echo|space|star", "echoes"), ("", "warmpad")],
    "synth": [
        ("hit|noise|crowd|\\bjs$|voice|orches|yipping|cyclist", ""), ("bell", "crystal"), ("strings", "synthstrings1"), ("brass", "synthbrass1"), ("pad|atmos", "warmpad"),
        ("pluck|pick|perc|stacc|short|step|arp|seq|stick|comp\\b|muted|wood", "synthpluck"), ("fifth|5th", "fifths"), ("sine|whistle|soft ?lead|theremin", "sinelead"),
        ("square|pulse|pwm|vintage|(?<!ge)mini|bit|chip|cheap", "squarelead"), ("trance|rave|hands ?up|super|unison|big|stack|power|club|dance|dancy|edm", "supersaw"),
        ("lead|saw|sync|mono|solo|wire|line|hook|dyna|gemini|oxygen|wheel", "sawlead"), ("poly|chord|comp|1984|interlude", "polysynth"), ("", "")],
    "percussion": [
        ("&|oud|hit|applause|sea|helicopter|gun|noise|timp.*roll", ""), ("vib", "vibes"), ("marimba", "marimba"), ("xylo", "xylophone"), ("glock", "glocken"), ("celesta", "celesta"),
        ("tubular|chime|church ?bell", "tubular"), ("timpani", "timpani"), ("harp", "harp"), ("kalimba", "kalimba"), ("dulcimer|santur", "dulcimer"), ("steel ?drum", "steeldrums"),
        ("music ?box", "musicbox"), ("koto", "koto"), ("banjo", "banjo"), ("sitar", "sitar"), ("fiddle", "fiddle"), ("bagpipe", "bagpipe"), ("", "")],
    "kit": [
        ("latin|cuba|percuss|china|chinese|india|arab|turk|symph|orch|sfx|effect|noise|vocal|beatbox|reverse|bass ?drum|cymbal|gospel|adlib|tabla|animal|african|brazil|gamelan|oriental|iran|kurd|"
         "khaliji|sequence|guitarist|indones|darbuka|riq|bendir|egypt|maghreb|persian|greek|spanish|flamenco|andalus|uruguay|comp$|samba|bongo|conga|timbale|clap|snare|hi-?hat|crash|tom\\b", ""),
        ("brush", "brushkit"), ("jazz", "jazzkit"), ("t8|808|trap|hip ?hop", "808kit"), ("t9|909|dance|house|edm|techno|dubstep|trance", "dancekit"),
        ("electro|analog|80s|machine|break|hit ?kit|punch|synth|digi", "electrokit"), ("rock|power|hard|heavy|gate", "rockkit"),
        ("room|studio|acoustic|ambien|warm", "roomkit"), ("standard|real|pop|live|schlager|session|dry|kit", "kit")],
}
_COMPILED = {area: [(re.compile(words, re.I), kind) for words, kind in rules] for area, rules in _RULES.items()}
# the area of a group of Yamaha's lists, by its words, and of a General MIDI sound
_GROUPS = [("drum ?kit", "kit"), ("e\\.? ?piano", "epiano"), ("accord", "accordion"), ("organ", "organ"), ("piano", "piano"), ("guitar", "guitar"), ("bass", "bass"),
           ("string|violin|watariyat", "strings"), ("choir", "choir"), ("brass", "brass"), ("wind|reed|pipe|sax", "woodwind"), ("pad", "pad"), ("synth", "synth"),
           ("perc|chromatic", "percussion")]
_PROGRAMS = [(range(4), "piano"), (range(4, 8), "epiano"), (range(8, 16), "percussion"), (range(16, 21), "organ"), (range(21, 24), "accordion"), (range(24, 32), "guitar"),
             (range(32, 40), "bass"), (range(40, 52), "strings"), (range(52, 55), "choir"), (range(56, 64), "brass"), (range(64, 80), "woodwind"), (range(80, 88), "synth"),
             (range(88, 104), "pad"), (range(104, 116), "percussion")]
# a name that says more than its group does (a group such as "Choir & Pad", or an organ sound with the number of a guitar)
_NAMES = [(re.compile(words, re.I), area) for words, area in [
    ("choir|humming|\\booh|\\baah|vocal|gospel|scat|boys|girls|\\bmmh|hmm|vox humana|harmony voice", "choir"), ("harpsi|clavi", "epiano"),
    ("suitcase|e\\. ?piano|electric ?piano|rhodes|tines?\\b|smooth ?tine|stage ?ep|galaxy ?ep|\\w+EP\\b|\\bEP\\b|^(DX|TX) (?!.*bass)", "epiano"), ("accordion|bandoneon|musette|harmonica|\\bharp$", "accordion")]]
_HAS = {"choir": ("strings", "pad"), "epiano": ("piano", "epiano"), "accordion": ("organ", "accordion")}      # the groups where this can be
_BASIC = re.compile(r"^(GM|XG)", re.I)                   # the simple sounds that all keyboards have
# a name that is more special than its kind, and names that say exactly what the kind is
_SPECIAL = re.compile(r"growl|fast|tack|stab|cornet|fl[ue]+gel|hard|fake|demo|detuned|key ?off|ksp| JS$| SW$|\\+|vel|pitchy|slide|pulse|swell|open$|lo-?fi|ahh ?lead|wild|vibra?$|ko$", re.I)
_BEST = {"808kit": "t8|808", "dancekit": "t9|909", "kit": "^(standard|real)", "brushkit": "real", "strings": "^(studio|concert|seattle)? ?strings", "cellos": "cellos|celli",
         "trumpet": "trumpet$", "tuba": "tuba", "choirooh": "ooh|uuh", "theatreorgan": "theatre$", "subbass": "sub ?bass",
         "horn": "^(french|symphony|mellow) ?horn", "steel12": "12 ?str", "grand": "concert ?grand|^grand ?piano", "mellowpiano": "warm ?(grand|piano)",
         "rhodes": "suitcase ?(ep|clean|soft|jazz)|^(cool! )?(electric|galaxy)", "clean": "clean|vintage(stage|amp|pure)", "choiraah": "choir|gospel ?voices",
         "nylon": "concert ?guitar|^nylon ?guitar|classical ?guitar", "brass": "pop ?(horns|brass)$|brass ?section|live! brass",
         "fingerbass": "finger ?bass|electric ?bass|vintage ?(round|dyno)", "crunch": "crunch|rock ?guitar$|vintage ?rock", "overdrive": "overdr"}
_LABEL = re.compile(r"^(Live!|Cool!|Sweet!|Revo!|S\.Art Lite) ")


@functools.cache
def _data() -> dict[str, list]:
    return json.loads(gzip.decompress(LISTS.read_bytes()))


def groups(keyboard: str) -> list[tuple[str, list[list]]]:
    """[(group, [[name, MSB, LSB, program 1 to 128, quality]])] of a keyboard, [] when it has no list."""
    return [tuple(x) for x in _data().get(keyboard, [])]


def sound_id(row) -> str:
    return f"{row[1]}/{row[2]}/{row[3]}"


def _fits(group: str) -> list[str]:
    return [area for words, area in _GROUPS if re.search(words, group, re.I)]


@functools.cache
def _known() -> dict[str, str]:
    """{name: its area} of the sounds that a keyboard has in a group with one kind of instrument. The lists have the same names: a sound
    that is in "Bass" on one keyboard is a bass in "Guitar & Bass" on another one."""
    count: dict[str, dict[str, int]] = {}
    for lists in _data().values():
        for group, rows in lists:
            fits = _fits(group)
            if len(fits) == 1 and not _BASIC.match(group):
                for row in rows:
                    areas = count.setdefault(row[0].replace(" ", "").lower(), {})
                    areas[fits[0]] = areas.get(fits[0], 0) + 1
    return {name: max(areas, key=areas.get) for name, areas in count.items()}


def _area(group: str, name: str, program: int) -> str:
    """group: "E.Guitar", "Legacy: Pad", "GM & XG: Reed", "Piano & E.Piano". program: 0 to 127."""
    by_program = next((area for programs, area in _PROGRAMS if program in programs), "")
    fits = _fits(group)
    if not fits or _BASIC.match(group):
        return "kit" if "kit" in fits else by_program
    # a group with two kinds of instrument ("Guitar & Bass"): the number of the sound says which one
    if len(fits) > 1 and _known().get(name.replace(" ", "").lower()) in fits:
        return _known()[name.replace(" ", "").lower()]
    if "bass" in fits and re.search(r"bass|\bsub\b", name, re.I):
        return "bass"
    if "choir" in fits and "pad" in fits:
        return "pad"                                             # the names say which ones are choirs
    return by_program if by_program in fits else fits[0]


def kind_of(group: str, name: str, msb: int, program: int) -> str:
    """The kind of a sound of a keyboard (library.py), or "". program: 1 to 128."""
    area = "kit" if group == KIT_GROUP or msb in (120, 126, 127) else _area(group, name, program - 1)
    if not area or msb == 64:                                    # 64: the sound effects
        return ""
    name = _LABEL.sub("", name)
    plain = library.by_program().get(program - 1, "")
    if not _BASIC.match(group):
        area = next((a for words, a in _NAMES if area in _HAS[a] and words.search(name)), area)
    if name.endswith("DX7") and area not in ("epiano", "bass", "synth"):
        return ""                                                # the Genos2 has an old synthesizer for each instrument
    for words, kind in _COMPILED[area]:
        if words.search(name):
            # the simple sets have one number for each instrument: when the name says nothing special, the number counts
            return plain if words.pattern == "" and _BASIC.match(group) and plain else kind
    return ""


def is_standard(row, kind: str) -> bool:
    """Does each program that reads MIDI files find the correct instrument? The numbers of a newer sound mean something only on the keyboard:
    50sVintageAmp, a clean guitar, is number 4 in bank 8, and number 4 of General MIDI is a piano. MIDI Song to Style shows "S.Art" for such a
    part, and no instrument (a picture in Yamaha's video). An XG tone generator is silent when it does not know a bank from 1 to 126 (MU80
    manual, page 117). A standard sound is in bank 0, and its number is in the General MIDI group of the instrument: the app shows
    "Guitar", and an unknown variation plays the basic sound."""
    _, msb, _, program, *_ = row
    if not kind:
        return msb in (0, 126, 127)
    sound = library.index()[kind]
    return msb == 127 if sound.get("kit") else msb == 0 and (program - 1) // 8 == sound["program"] // 8


@functools.lru_cache(8)
def by_kind(keyboard: str) -> dict[str, list[list]]:
    """{kind: the sounds of the keyboard of this kind, the best first}: its own new sounds before the older ones ("Legacy") and the
    simple ones ("GM & XG"); a plain sound before one with a special name. The number of a sound says what it is in the standard banks only."""
    found: dict[str, list[tuple[float, list]]] = {}
    for n, (group, rows) in enumerate(groups(keyboard)):
        for k, row in enumerate(rows):
            kind = kind_of(group, row[0], row[1], row[3])
            if kind:
                cost = (3 * group.startswith("Legacy") + 6 * bool(_BASIC.match(group)) + (0, 0.8, -0.5)[row[4]] + len(row[0]) / 25 + 0.01 * k + 0.001 * n
                        + 2 * (row[1] in (0, 121) and row[3] - 1 != library.index()[kind]["program"] and not library.index()[kind].get("kit"))
                        + 1.5 * bool(_SPECIAL.search(row[0])) - BEST * bool(re.search(_BEST.get(kind, "^$"), row[0], re.I)))
                found.setdefault(kind, []).append((cost, row))
    return {kind: [row for _, row in sorted(rows, key=lambda r: r[0])] for kind, rows in found.items()}


def nearest(keyboard: str, kinds: list[str], standard: bool = False) -> list[tuple[list, str]]:
    """The sounds of the keyboard that are nearest to the song, the nearest first: [(sound, kind)]. kinds: the nearest kind first. The first
    two kinds give two sounds each and the third one gives one, if the keyboard has them. standard: only sounds that Yamaha's app knows, if
    there are any (is_standard)."""
    have = by_kind(keyboard)
    rows = [[r for r in have.get(k, []) if is_standard(r, k)] for k in kinds] if standard else []
    if not any(rows):
        rows = [have.get(k, []) for k in kinds]
    out: list[tuple[int, int]] = []
    order = sorted((i + 1.3 * j, i, j) for i in range(len(rows)) for j in range(len(rows[i])))
    used: set[str] = set()
    for _, i, j in order:
        name = rows[i][j][0].replace(" ", "").lower()
        if name not in used and len(out) < NEAREST:                 # two groups can have a sound with the same name
            used.add(name)
            out.append((i, j))
    return [(rows[i][j], kinds[i]) for i, j in sorted(out)]
