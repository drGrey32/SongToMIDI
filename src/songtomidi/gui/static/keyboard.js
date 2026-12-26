/* The file manager of the keyboard on the USB cable (DESIGN.md 4.19): the folders of the keyboard at the side, the contents of one folder as
   tiles, and what the user can do with them in the menu of a right click. Each function is in one place. It works as each file manager does: a
   click selects, Ctrl or ⌘ and Shift select more, a double click opens a folder, a tile goes into another folder when it is dragged there. Only
   the functions that a real keyboard of this model did are there (`can`, usb.PROVEN). app.js gives this file its helpers (SongToMIDIKeyboard.start). */
"use strict";

window.SongToMIDIKeyboard = { start({ $, el, icon, api, state, size, amount, words, setText, setProblem, openModal, closeModal, closesWith, folderName, showFolder, filesOf }) {
  const box = $("plug"), button = $("plug-btn"), note = $("plug-note"), grid = $("files-grid"), side = $("files-side"), menu = $("files-menu"), erase = $("erase-dialog");
  const PICTURES = { sty: "keys", prs: "keys", mid: "note", mp3: "note", wav: "note" };
  const MAC = /mac/i.test(navigator.userAgent), PAUSE_MS = 1000;
  let asked = 0, can = [], drives = [], busy = false, copying = "";
  let known = new Map();        // the path of each file and folder that was read: its row
  let tops = [];                // the places at the side: the folders of the keyboard itself, and its USB flash drives
  let here = "", rows = [];     // the folder that shows, and its contents
  let chosen = new Set(), first = "";        // the paths that are selected, and the tile where Shift starts
  let moving = null, naming = false, dragged = [];        // the rows that get a new place; a name is being typed; the rows under the pointer
  let used = 0, pressed = false, looking = false;         // the time of the last move of the mouse or key here; a button of the mouse is down; look() runs

  const parentOf = (path) => { let i = path.length - 2; while (i > 0 && path.slice(i, i + 2) !== "5c") i -= 2; return path.slice(0, Math.max(0, i)); };
  const within = (path, folder) => (path + "5c").startsWith(folder + "5c");
  const up = () => (tops.includes(here) ? "" : parentOf(here));        // the folder above this one
  const selected = () => rows.filter((r) => chosen.has(r.path));
  const tileOf = (path) => [...grid.children].find((x) => x.dataset.path === path);
  const named = (list) => (list.length === 1 ? "“" + list[0].name + "”" : amount(list.length, list.every((r) => r.folder) ? "folder" : list.some((r) => r.folder) ? "item" : "file"));
  /* Can these files and folders go into this folder? */
  const fits = (to, list) => { const f = known.get(to); return !!f && f.takes && list.length > 0 && list.every((r) => parentOf(r.path) !== to && !within(to, r.path)); };

  function press(name, look, act) {
    const b = el("button", "btn " + look, name);
    b.type = "button";
    b.addEventListener("click", act);
    return b;
  }
  /* What the user can do with these files and folders: [name, key, function]. The last one deletes. */
  function functions(list) {
    const free = list.length > 0 && list.every((r) => !r.fixed), one = list.length === 1 && list[0], out = [];
    if (busy) return out;                                            // one change after the other: the line at the bottom says what runs
    if (one && one.folder) out.push(["Open", "Enter", () => open(one.path)]);
    if (moving) return out;
    if (list.length && list.every((r) => !r.folder) && can.includes("copy")) out.push(["Copy to computer", "", () => copy(list)]);
    if (one && free && can.includes("rename")) out.push(["Rename", "F2", () => askName(one)]);
    if (free && can.includes("move")) out.push(["Move", "", () => startMove(list)]);
    if (free && list.every((r) => can.includes(r.folder ? "folder" : "delete"))) out.push(["Delete…", MAC ? "⌘ ⌫" : "Delete", () => askErase(list)]);
    return out;
  }
  const canMake = () => can.includes("folder") && !!(known.get(here) || {}).takes;

  // ---- What shows -----------------------------------------------------------------------------------------------------
  function picture(row) {
    const pic = el("span", "tile-pic"), sheet = icon("file"), end = row.folder ? "" : row.name.split(".").pop().toLowerCase();
    sheet.setAttribute("class", row.folder ? "tile-folder" : "tile-sheet");
    sheet.querySelector("use").setAttribute("href", row.folder ? "#f-folder" : "#f-sheet");
    pic.append(sheet);
    if (PICTURES[end]) pic.append(icon(PICTURES[end]));
    return pic;
  }
  function tile(row) {
    const t = el("div", "tile");
    t.setAttribute("role", "option");
    t.dataset.path = row.path;
    t.draggable = !row.fixed && can.includes("move");
    t.title = row.name;
    t.append(picture(row), el("span", "tile-name", row.name));
    if (!row.folder) t.append(el("span", "tile-size num", size(row.bytes)));
    return t;
  }
  function render() {
    naming = false;
    grid.replaceChildren(...rows.map(tile));
    $("files-empty").hidden = rows.length > 0 || !here;
    const path = [];
    for (let p = here; p; p = tops.includes(p) ? "" : parentOf(p)) path.unshift(p);
    $("files-path").replaceChildren(...path.map((p) => el("li", null, known.get(p).name)));
    side.replaceChildren(...drives.map((d) => {
      const part = el("div", "side-drive"), ul = el("ul");
      ul.append(...d.folders.map((r) => { const li = el("li"); li.append(place(r, "folder")); return li; }));
      part.append(...(d.folders.length ? [el("p", "side-name", d.name), ul] : [place(d, "keys")]), el("p", "side-free num", size(d.free) + " free"));
      return part;
    }));
    paint();
  }
  /* A button at the side that goes to a folder; a tile can be dropped on it */
  function place(row, image) {
    const b = el("button", "side-place");
    b.type = "button";
    b.dataset.path = row.path;
    b.append(icon(image), el("span", null, row.name));
    if (within(here, row.path)) b.setAttribute("aria-current", "true");
    b.addEventListener("click", () => open(row.path));
    return b;
  }
  /* The selection, the bottom of the window, and New folder */
  function paint() {
    const now = selected(), focus = tileOf(first) || grid.firstElementChild;
    for (const t of grid.children) {
      t.setAttribute("aria-selected", String(chosen.has(t.dataset.path)));
      t.tabIndex = t === focus ? 0 : -1;
      t.toggleAttribute("data-moves", !!moving && moving.some((r) => r.path === t.dataset.path));
    }
    $("files-new").hidden = busy || !canMake() || !!moving;
    $("files-back").disabled = busy || !up();
    for (const b of side.querySelectorAll("button")) b.disabled = busy;
    $("files-hint").hidden = busy || !!moving || !can.length || rows.every((r) => r.fixed);
    const go = press("Move here", "primary", () => move(moving, here));
    go.disabled = !moving || !fits(here, moving);
    $("files-do").replaceChildren(...(moving && !busy ? [press("Cancel", "quiet", () => { moving = null; count(); paint(); }), go] : []));
  }
  /* The line at the bottom when there is nothing else to say: what is selected, or what is here */
  function count() {
    const now = selected(), files = now.filter((r) => !r.folder);
    setText(note, moving ? "Open the new folder for " + named(moving) + "." : !here ? "" : !now.length ? amount(rows.length, "item")
      : (now.length === 1 ? now[0].name : amount(now.length, "item") + " selected") + (files.length ? ", " + size(files.reduce((a, r) => a + r.bytes, 0)) : ""));
  }
  /* An answer of the keyboard: the contents of these folders now, the free space, and the files of this song when the sent style left its place */
  function learn(answer) {
    for (const f of answer.folders || []) {
      for (const r of f.rows) known.set(r.path, r);
      drives.find((d) => within(f.path, d.path)).free = f.free;
      if (f.path === here) rows = f.rows;
    }
    if ((answer.files || []).length) filesOf(answer.files);
  }
  function select(paths, from = paths[paths.length - 1] || "") {
    chosen = new Set(paths);
    first = from;
    paint();
    count();
  }
  function focusOn(path) {
    const t = tileOf(path) || tileOf(first) || grid.firstElementChild;
    if (t) t.focus(); else $("plug-h").focus();
  }

  /* Open a folder. It is read each time. */
  async function open(path, from = "") {
    if (busy) return;
    const mine = ++asked;
    if (!moving) setText(note, "Reading “" + known.get(path).name + "”…");
    let got;
    try { got = await api.keyboardFiles(path); } catch (e) { if (mine === asked) setProblem(note, words(e)); return; }
    if (mine !== asked) return;
    here = path;
    chosen.clear();
    first = from;                              // the folder that the user comes from has the focus
    learn(got);
    render();
    count();
    focusOn(from);
  }
  /* Back: the folder that this one is in, not the place that the user saw before */
  const goBack = () => { if (up()) open(up(), here); };

  /* The user changes files on the keyboard too, and the keyboard does not say so: SongToMIDI must look. The screen and the keys of the keyboard stop
     for each look. So it never looks while the user is at the keyboard, and looks at once when the user comes back to the computer: at the first
     move of the mouse, or the first key, after a pause. It does not look while a style plays, because the music would stop: then at the next move. */
  const quiet = () => box.open && !!here && !busy && !naming && !pressed && !dragged.length && menu.hidden && !erase.open;
  async function look() {
    if (looking || !quiet()) return;
    const mine = asked, all = () => JSON.stringify([rows, drives.map((d) => d.free)]), before = all();
    let got = null, problem = null;
    looking = true;
    try { got = await api.keyboardFiles(here, true); } catch (e) { problem = e; }
    looking = false;
    if (mine !== asked || !quiet() || (problem && problem.code === "playing")) { used = 0; return; }
    if (problem) { goBack(); return; }                    // this folder is gone
    learn(got);
    if (all() === before) return;
    const focus = grid.contains(document.activeElement);
    render();
    select([...chosen].filter((x) => rows.some((r) => r.path === x)), first);
    if (focus) focusOn(first);
  }
  for (const x of ["pointermove", "keydown"]) box.addEventListener(x, () => { const now = performance.now(), back = now - used > PAUSE_MS; used = now; if (back) look(); }, true);
  for (const x of ["pointerdown", "pointerup", "pointercancel"]) window.addEventListener(x, () => { pressed = x === "pointerdown"; }, true);
  window.addEventListener("focus", look);

  // ---- Changes on the keyboard ----------------------------------------------------------------------------------------
  /* One step for each file or folder. -> the answers; it stops at a problem, and the line at the bottom says it */
  async function run(list, doing, body) {
    if (busy) return [];
    busy = true;
    const mine = asked, out = [];
    box.setAttribute("aria-busy", "true");
    paint();
    focusOn(first);
    try {
      for (const [i, row] of list.entries()) {
        setText(note, doing + " “" + row.name + "”" + (list.length > 1 ? ", " + (i + 1) + " of " + list.length : "") + "…");
        const r = await api.keyboardDo(body(row));
        if (mine !== asked) break;                                // another keyboard is on the cable
        learn(r);
        out.push(r);
      }
    } catch (e) { if (mine === asked) setProblem(note, words(e)); }
    busy = false;
    box.removeAttribute("aria-busy");
    paint();
    return out;
  }
  /* The changes show; these files are selected now */
  function done(list, answers, paths, text) {
    render();
    select(paths);
    focusOn(paths[0]);
    if (answers.length === list.length) setText(note, text);
  }
  async function copy(list) {
    copying = list[0].name;
    const got = await run(list, "Copying", (row) => { copying = row.name; return { do: "copy", path: row.path }; });
    copying = "";
    if (got.length === list.length) note.replaceChildren((list.length === 1 ? "“" + got[0].name + "” is" : amount(list.length, "file") + " are") + " in the folder “" + folderName(got[0].folder) + "”. ",
      press("Show in folder", "quiet", () => showFolder("keyboard", note)));
  }
  /* A new name, or the name of a new folder: in the tile, as in each file manager. Enter or a click next to it keeps the name; Escape does not. */
  function askName(row) {
    if (busy || naming) return;
    const fresh = !row, dot = fresh || row.folder ? 0 : row.name.lastIndexOf("."), end = dot > 0 ? row.name.slice(dot) : "";
    const t = fresh ? tile({ name: "New folder", path: "", folder: true, fixed: true }) : tileOf(row.path), input = el("input", "text-field"), was = fresh ? "" : row.name.slice(0, row.name.length - end.length);
    if (fresh) grid.prepend(t);
    $("files-empty").hidden = true;
    t.draggable = false;
    input.type = "text";
    input.id = "file-name";
    input.maxLength = 50 - end.length;
    input.autocomplete = "off";
    input.spellcheck = false;
    input.value = was || "New folder";
    input.setAttribute("aria-label", fresh ? "Name of the new folder" : "New name for " + row.name);
    t.querySelector(".tile-name").replaceWith(input);
    naming = true;
    setText(note, "Press Enter to keep the name, or Escape to cancel.");
    $("files-hint").hidden = true;
    const cancel = () => { render(); count(); focusOn(fresh ? "" : row.path); };
    let refused = "";                            // a name that the keyboard did not take: a click next to it then cancels
    const keep = async (left) => {
      if (!naming) return;
      const name = input.value.trim();
      if (!name || name === was || (left && name === refused)) { cancel(); return; }
      naming = false;
      const list = [fresh ? { name, path: here } : row], got = await run(list, fresh ? "Making the folder" : "Renaming", () => ({ do: fresh ? "folder" : "rename", path: fresh ? here : row.path, name }));
      if (!got.length) {
        refused = name;
        if (input.isConnected) { naming = true; input.focus(); }           // the line at the bottom says why: the user can type another name
        return;
      }
      const now = (known.get(got[0].path) || { name }).name;
      done(list, got, [got[0].path], fresh ? "The folder “" + now + "” is on the keyboard." : "“" + row.name + "” is now “" + now + "”.");
    };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.isComposing) return;
      if (e.key === "Enter") { e.preventDefault(); keep(false); }
      if (e.key === "Escape") { e.preventDefault(); cancel(); }
    });
    input.addEventListener("blur", () => { if (input.isConnected && document.hasFocus()) keep(true); });
    input.focus();
    input.select();
  }
  /* Move: the user opens the new folder and clicks "Move here", as on the keyboard itself, or drags the tiles. */
  function startMove(list) {
    moving = list;
    count();
    paint();
    focusOn(list[0].path);
  }
  async function move(list, to) {
    const name = named(list), got = await run(list, "Moving", (row) => ({ do: "move", path: row.path, to }));
    if (!got.length) return;                                   // the user can choose another folder
    moving = null;
    done(list, got, to === here ? got.map((r) => r.path) : [], name + (list.length > 1 ? " are" : " is") + " in “" + known.get(to).name + "”.");
  }
  /* Delete, with one question: the keyboard cannot bring it back (STATE-07). */
  let erasing = [];
  function askErase(list) {
    const kind = (list.some((r) => r.folder) ? (list.every((r) => r.folder) ? "folder" : "item") : "file") + (list.length > 1 ? "s" : "");
    erasing = list;
    setText($("erase-h"), "Delete " + named(list));
    setText($("erase-text"), "This deletes the " + kind + (list.some((r) => r.folder) ? " and all files in " + (list.length > 1 ? "them" : "it") : "") + " from the " + state.plugged.model + ". You cannot undo this.");
    setText($("erase-cancel"), "Keep " + kind);
    setText($("erase-confirm"), "Delete " + kind);
    openModal(erase, $("erase-cancel"));
  }
  closesWith(erase, $("erase-cancel"), () => closeModal(erase, tileOf(first) || $("plug-h")));
  $("erase-confirm").addEventListener("click", async () => {
    const list = erasing, last = rows.findIndex((r) => r.path === list[list.length - 1].path);
    closeModal(erase, $("plug-h"));
    const got = await run(list, "Deleting", (row) => ({ do: "delete", path: row.path }));
    if (!got.length) return;
    const next = rows[Math.min(rows.length - 1, Math.max(0, last - list.length + 1))];
    done(list, got, [], named(list) + (list.length > 1 ? " are" : " is") + " deleted.");
    if (next) { first = next.path; paint(); focusOn(next.path); }
  });

  // ---- The menu of a right click --------------------------------------------------------------------------------------------
  function openMenu(x, y, items) {
    if (!items.length) return;
    menu.replaceChildren(...items.flatMap(([name, key, act], i) => {
      const b = el("button", "menu-item");
      b.type = "button";
      b.setAttribute("role", "menuitem");
      b.tabIndex = -1;
      b.append(el("span", null, name), el("span", "menu-key", key));
      b.addEventListener("click", () => { closeMenu(); act(); });
      return i && name === "Delete…" ? [el("hr"), b] : [b];
    }));
    menu.hidden = false;
    const r = menu.getBoundingClientRect(), GAP = 4;
    menu.style.left = Math.max(GAP, Math.min(x + GAP, innerWidth - r.width - GAP)) + "px";
    menu.style.top = Math.max(GAP, y + GAP + r.height > innerHeight ? y - r.height - GAP : y + GAP) + "px";
    menu.firstChild.focus({ preventScroll: true });
  }
  function closeMenu() {
    if (menu.hidden) return;
    menu.hidden = true;
    focusOn(first);
  }
  menu.addEventListener("keydown", (e) => {
    const all = [...menu.querySelectorAll("button")], at = all.indexOf(document.activeElement), to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
    if (to !== undefined) all[(to + all.length) % all.length].focus();
    else if (e.key === "Escape" || e.key === "Tab") closeMenu();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  menu.addEventListener("contextmenu", (e) => e.preventDefault());
  for (const x of ["scroll", "resize"]) window.addEventListener(x, () => { menu.hidden = true; }, true);
  box.addEventListener("pointerdown", (e) => { if (!menu.contains(e.target)) menu.hidden = true; });
  function menuOf(t, x, y) {
    if (!chosen.has(t.dataset.path)) select([t.dataset.path]);
    openMenu(x, y, functions(selected()));
  }
  $("files-room").addEventListener("contextmenu", (e) => {
    const t = e.target.closest(".tile");
    if (e.target.closest("input")) return;                       // the menu of the browser, for the text
    e.preventDefault();
    if (t) menuOf(t, e.clientX, e.clientY);
  });

  // ---- The mouse and the keys on the tiles ------------------------------------------------------------------------------------
  /* From the tile where the selection started to this one */
  function upTo(path) {
    const a = Math.max(0, rows.findIndex((r) => r.path === first)), b = rows.findIndex((r) => r.path === path);
    select(rows.slice(Math.min(a, b), Math.max(a, b) + 1).map((r) => r.path), first || path);
  }
  $("files-room").addEventListener("click", (e) => {
    const t = e.target.closest(".tile"), path = t && t.dataset.path;
    if (naming || busy) return;
    if (!t) { if (chosen.size) select([], first); return; }
    if (e.shiftKey) upTo(path);
    else if (e.ctrlKey || e.metaKey) select(chosen.has(path) ? [...chosen].filter((x) => x !== path) : [...chosen, path], path);
    else select([path]);
    t.focus();
  });
  grid.addEventListener("dblclick", (e) => {
    const t = e.target.closest(".tile"), row = t && !naming && known.get(t.dataset.path);
    if (row && row.folder) open(row.path);
  });
  grid.addEventListener("keydown", (e) => {
    const t = e.target.closest(".tile"), all = [...grid.children], at = all.indexOf(t), command = e.ctrlKey || e.metaKey;
    if (!t || busy) return;
    const across = Math.max(1, all.findIndex((x) => x.offsetTop > all[0].offsetTop)), wide = all.some((x) => x.offsetTop > all[0].offsetTop) ? across : all.length;
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, ArrowDown: at + wide, ArrowUp: at - wide, Home: 0, End: all.length - 1 }[e.altKey ? "" : e.key];
    const does = (name) => { const f = functions(selected()).find((x) => x[0] === name); if (f) f[2](); };
    if (to !== undefined) {
      const next = all[to];
      if (next) { if (e.shiftKey) upTo(next.dataset.path); else select([next.dataset.path]); next.tabIndex = 0; next.focus(); }
    } else if (e.key === "Enter") does("Open");
    else if (e.key === " ") select(chosen.has(t.dataset.path) ? [...chosen].filter((x) => x !== t.dataset.path) : [...chosen, t.dataset.path], t.dataset.path);
    else if (e.key === "F10" && e.shiftKey) { const r = t.getBoundingClientRect(); menuOf(t, r.left + r.width / 2, r.top + r.height / 2); }
    else if (e.key === "F2") does("Rename");
    else if (e.key === "Delete" || (e.key === "Backspace" && command)) does("Delete…");
    else if (e.key === "Backspace" || (e.key === "ArrowLeft" && e.altKey)) goBack();
    else if (e.key === "a" && command) select(rows.map((r) => r.path), first);
    else if (e.key === "Escape" && (moving || chosen.size)) { moving = null; select([], first); }
    else if (e.key.length === 1 && !command) {                      // the first letter of a name goes to the next file with it
      const hits = rows.filter((r) => r.name.toLowerCase().startsWith(e.key.toLowerCase())), hit = hits.find((r) => rows.indexOf(r) > at) || hits[0];
      if (hit) { select([hit.path]); focusOn(hit.path); }
    } else return;
    e.preventDefault();
    e.stopPropagation();
  });
  $("files-back").addEventListener("click", goBack);
  $("files-new").addEventListener("click", () => askName(null));

  // Drag tiles onto a folder: a tile, or a place at the side
  const over = (e) => { const t = e.target.closest("[data-path]"); return t && fits(t.dataset.path, dragged) ? t : null; };
  const calm = () => { for (const x of box.querySelectorAll("[data-over]")) x.removeAttribute("data-over"); };
  grid.addEventListener("dragstart", (e) => {
    const path = e.target.closest(".tile").dataset.path;
    if (!chosen.has(path)) select([path]);
    if (busy || !functions(selected()).some((f) => f[0] === "Move")) { e.preventDefault(); return; }
    dragged = selected();
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragged.map((r) => r.name).join("\n"));
    box.toggleAttribute("data-drags", true);
  });
  box.addEventListener("dragover", (e) => {
    const t = over(e);
    calm();
    if (!t) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    t.toggleAttribute("data-over", true);
  });
  box.addEventListener("drop", (e) => { const t = over(e), list = dragged; if (t) { e.preventDefault(); move(list, t.dataset.path); } });
  box.addEventListener("dragend", () => { dragged = []; calm(); box.removeAttribute("data-drags"); });

  // ---- Open the window --------------------------------------------------------------------------------------------------------
  async function show() {
    const mine = ++asked;
    [known, here, rows, chosen, first, moving, drives, tops, can] = [new Map(), "", [], new Set(), "", null, [], [], []];
    if (state.plugged) setText($("plug-h"), state.plugged.model);
    render();
    setText(note, state.plugged ? "Reading the keyboard…" : "The keyboard is not connected.");
    if (!state.plugged) return;
    let got;
    try { got = await api.keyboardFiles(""); } catch (e) { if (mine === asked) setProblem(note, words(e)); return; }
    if (mine !== asked) return;
    can = got.can;
    drives = got.drives;
    const places = drives.flatMap((d) => (d.folders.length ? d.folders : [{ name: d.name, path: d.path, folder: true, fixed: true, takes: false }]));
    for (const p of places) known.set(p.path, p);
    tops = places.map((p) => p.path);
    used = performance.now();
    render();
    count();
    if (places.length) open((places.find((p) => p.name === "STYLE") || places[0]).path);
  }
  button.addEventListener("click", () => { if (!busy) show(); openModal(box, $("plug-h")); });       // a copy goes on while the window is closed
  closesWith(box, $("plug-close"), () => { menu.hidden = true; closeModal(box, button.hidden ? $("history-btn") : button); });

  return {
    /* Another keyboard is on the cable, or none */
    changed: () => { if (box.open) { if (erase.open) closeModal(erase, $("plug-h")); show(); } },
    /* How much of the file is here (per cent), while one is copied */
    copied: (part) => { if (copying && part) setText(note, "Copying “" + copying + "”… " + part + " %"); },
  };
} };
