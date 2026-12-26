/* The file manager of the keyboard on the USB cable (DESIGN.md 4.19): a window with its drives and folders at the side, the files as tiles, and
   what the user can do with them in the menu of a right click and in the bar at the bottom. It works as each file manager does: a click selects,
   Ctrl or ⌘ and Shift select more, a double click opens a folder, a tile goes into another folder when it is dragged there. Only the functions
   that the keyboard showed in the test of SongToMIDI are there (`can`). app.js gives this file its helpers (SongToMIDIKeyboard.start). */
"use strict";

window.SongToMIDIKeyboard = { start({ $, el, icon, api, state, size, amount, words, setText, setProblem, openModal, closeModal, closesWith, folderName, showFolder, filesOf }) {
  const box = $("plug"), button = $("plug-btn"), note = $("plug-note"), grid = $("files-grid"), side = $("files-side"), menu = $("files-menu"), erase = $("erase-dialog");
  const NAMES = { copy: "copy files to the computer", delete: "delete files", rename: "rename files", folder: "make folders", move: "move files" };
  const PICTURES = { sty: "keys", prs: "keys", mid: "note", mp3: "note", wav: "note" };
  const MAC = /mac/i.test(navigator.userAgent);
  let asked = 0, can = [], drives = [], busy = false, copying = "";
  let known = new Map();        // the path of each file and folder that was read: its row
  let here = "", rows = [];     // the folder that shows, and its contents
  let trail = [];               // the folders before it, for Back
  let chosen = new Set(), first = "";        // the paths that are selected, and the tile where Shift starts
  let moving = null, naming = false, dragged = [];        // the rows that get a new place; a name is being typed; the rows under the pointer

  const parentOf = (path) => { let i = path.length - 2; while (i > 0 && path.slice(i, i + 2) !== "5c") i -= 2; return path.slice(0, Math.max(0, i)); };
  const within = (path, folder) => (path + "5c").startsWith(folder + "5c");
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
    for (let p = here; p; p = parentOf(p)) path.unshift(p);
    $("files-path").replaceChildren(...path.map((p) => {
      const li = el("li"), name = (known.get(p) || {}).name;
      li.append(p === here ? el("span", "crumb", name) : place(p, "crumb", name));
      if (p === here) li.firstChild.setAttribute("aria-current", "page");
      return li;
    }));
    side.replaceChildren(...drives.map((d) => {
      const part = el("div", "side-drive"), ul = el("ul");
      part.append(place(d.path, "side-place", d.name, "keys"));
      ul.append(...d.rows.filter((r) => r.folder).map((r) => { const li = el("li"); li.append(place(r.path, "side-place", r.name, "folder")); return li; }));
      part.append(ul, el("p", "side-free num", size(d.free) + " free"));
      return part;
    }));
    paint();
  }
  /* A button that goes to a folder; a tile can be dropped on it */
  function place(path, look, name, image) {
    const b = el("button", look);
    b.type = "button";
    b.dataset.path = path;
    if (image) b.append(icon(image));
    b.append(el("span", null, name));
    if (path === here) b.setAttribute("aria-current", "true");
    b.addEventListener("click", () => open(path));
    return b;
  }
  /* The selection, the bar at the bottom, and New folder */
  function paint() {
    const now = selected(), focus = tileOf(first) || grid.firstElementChild;
    for (const t of grid.children) {
      t.setAttribute("aria-selected", String(chosen.has(t.dataset.path)));
      t.tabIndex = t === focus ? 0 : -1;
      t.toggleAttribute("data-moves", !!moving && moving.some((r) => r.path === t.dataset.path));
    }
    $("files-new").hidden = busy || !canMake() || !!moving;
    $("files-back").disabled = busy || !trail.length;
    for (const b of box.querySelectorAll(".side-place, button.crumb")) b.disabled = busy;
    const bar = $("files-do");
    if (moving) {
      const go = press("Move here", "primary", () => move(moving, here));
      go.disabled = !fits(here, moving);
      bar.replaceChildren(press("Cancel", "quiet", () => { moving = null; count(); paint(); }), go);
    } else bar.replaceChildren(...functions(now).map(([name, , act]) => press(name, "quiet", act)));
  }
  /* The line at the bottom when there is nothing else to say: what is selected, or what is here */
  function count() {
    const now = selected(), files = now.filter((r) => !r.folder);
    setText(note, moving ? "Open the new folder for " + named(moving) + "." : !here ? "" : !now.length ? amount(rows.length, "item")
      : (now.length === 1 ? now[0].name : amount(now.length, "item") + " selected") + (files.length ? ", " + size(files.reduce((a, r) => a + r.bytes, 0)) : ""));
  }
  function learn(path, list) {
    for (const r of list) known.set(r.path, r);
    const drive = drives.find((d) => d.path === path);
    if (drive) drive.rows = list;
    if (path === here) rows = list;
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

  /* Open a folder. It is read each time: the user can change it on the keyboard too. */
  async function open(path, back = false) {
    if (busy) return;
    const mine = ++asked;
    if (!moving) setText(note, "Reading “" + known.get(path).name + "”…");
    let list;
    try { list = (await api.keyboardFiles(path)).rows; } catch (e) { if (mine === asked) setProblem(note, words(e)); return; }
    if (mine !== asked) return;
    if (back) trail.pop(); else if (path !== here) trail.push(here);
    here = path;
    chosen.clear();
    first = "";
    learn(path, list);
    render();
    count();
    focusOn("");
  }
  const goBack = () => { if (trail.length) open(trail[trail.length - 1], true); };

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
        for (const f of r.folders || []) learn(f.path, f.rows);
        if (body(row).do !== "copy") trail = trail.filter((p) => !within(p, row.path));
        if ((r.files || []).length) filesOf(r.files);           // the style of this song left its place: it can be sent again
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
    t.dataset.names = "";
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
    $("files-do").replaceChildren();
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
  $("files-room").addEventListener("contextmenu", (e) => {
    if (e.target.closest("input")) return;                       // the menu of the browser, for the text
    e.preventDefault();
    if (busy || !here) return;
    const t = e.target.closest(".tile"), r = (t || grid).getBoundingClientRect(), byKey = e.button !== 2;      // the menu key: under the tile that has the focus
    if (t && !chosen.has(t.dataset.path)) select([t.dataset.path]);
    if (!t) select([], first);
    const into = moving && fits(here, moving) ? [["Move here", "", () => move(moving, here)]] : [];
    openMenu(byKey ? r.left + r.width / 2 : e.clientX, byKey ? r.top + r.height / 2 : e.clientY, into.concat(t ? functions(selected())
      : [...(canMake() ? [["New folder", "", () => askName(null)]] : []), ...(rows.length ? [["Select all", MAC ? "⌘ A" : "Ctrl+A", () => select(rows.map((x) => x.path))]] : [])]));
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

  // Drag tiles onto a folder: a tile, a place at the side, or a part of the path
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
    [known, here, rows, trail, chosen, first, moving, drives] = [new Map(), "", [], [], new Set(), "", null, []];
    if (state.plugged) setText($("plug-h"), state.plugged.model);
    render();
    setText(note, !state.plugged ? "The keyboard is not connected."
      : state.plugged.tested ? "Reading the keyboard…" : "Reading the keyboard. The first time, SongToMIDI tests it with its own small file. Your files do not change.");
    if (!state.plugged) return;
    let got;
    try { got = await api.keyboardFiles(""); } catch (e) { if (mine === asked) setProblem(note, words(e)); return; }
    if (mine !== asked) return;
    can = got.can;
    drives = got.drives;
    for (const d of drives) { known.set(d.path, { name: d.name, path: d.path, folder: true, fixed: true, takes: false }); learn(d.path, d.rows); }
    if (drives.length) [here, rows] = [drives[0].path, drives[0].rows];
    render();
    count();
    const not = Object.keys(NAMES).filter((x) => !can.includes(x)).map((x) => NAMES[x]);
    if (not.length || got.left.length) setText(note, [not.length ? "SongToMIDI cannot do this on this keyboard: " + not.join(", ") + "." : "",
      got.left.length ? "“" + got.left.join("”, “") + "” from the test stays on the keyboard. You can delete it there." : ""].filter(Boolean).join(" "));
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
