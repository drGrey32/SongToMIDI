/* The drawer with the files of the keyboard on the USB cable (DESIGN.md 4.19): its drives, folders and files, and what the user can do with them.
   A click on a file shows its functions; an open folder has its functions on top of its list. Only the functions that the keyboard showed in the
   test of SongToMIDI are there (`can`). app.js gives this file its helpers (SongToMIDIKeyboard.start). */
"use strict";

window.SongToMIDIKeyboard = { start({ $, el, api, state, size, words, setText, setProblem, openModal, closeModal, closesWith, folderName, showFolder, filesOf }) {
  const drawer = $("plug"), button = $("plug-btn"), note = $("plug-note"), erase = $("erase-dialog");
  const NAMES = { copy: "copy files to the computer", delete: "delete files", rename: "rename files", folder: "make folders", move: "move files" };
  let asked = 0, can = [], busy = false, copying = "";
  let chosen = null;            // the file whose functions show: { li, row }
  let moving = null;            // the file or folder that gets a new place: { row, parent }
  let lists = new Map();        // the path of each folder that is open or was open: { ul, tools, row }

  function press(name, look, act) {
    const b = el("button", "btn " + look, name);
    b.type = "button";
    b.addEventListener("click", act);
    return b;
  }
  /* The functions of a file, or of a folder that is open */
  function functions(row, parent) {
    const list = [], free = !row.fixed;
    if (row.folder && row.takes && can.includes("folder")) list.push(press("New folder", "quiet", () => askName(row, parent, true)));
    if (!row.folder && can.includes("copy")) list.push(press("Copy to computer", "quiet", () => copy(row)));
    if (free && can.includes("rename")) list.push(press("Rename", "quiet", () => askName(row, parent, false)));
    if (free && can.includes("move")) list.push(press("Move", "quiet", () => startMove(row, parent)));
    if (free && can.includes(row.folder ? "folder" : "delete")) list.push(press("Delete", "quiet", () => askErase(row, parent)));
    return list;
  }
  function closeFile() {
    if (!chosen) return;
    chosen.li.querySelector(".file-do").remove();
    chosen.li.querySelector(".file-row").setAttribute("aria-expanded", "false");
    chosen = null;
  }
  function openFile(li, row, parent) {
    const again = chosen && chosen.li === li;
    closeFile();
    if (again || moving) return;
    const box = el("div", "file-do buttons");
    box.append(...functions(row, parent));
    li.append(box);
    li.querySelector(".file-row").setAttribute("aria-expanded", "true");
    chosen = { li, row };
  }
  function fileNode(row, parent) {
    const li = el("li", "file"), parts = [el("span", "file-name", row.name), el("span", "file-size num", size(row.bytes))];
    if (!functions(row, parent).length) {
      const line = el("div", "file-row");
      line.append(...parts);
      li.append(line);
      return li;
    }
    const b = el("button", "file-row");
    b.type = "button";
    b.setAttribute("aria-expanded", "false");
    b.append(...parts);
    b.addEventListener("click", () => openFile(li, row, parent));
    li.append(b);
    return li;
  }
  /* A folder reads its contents when it opens: the keyboard cannot play while it is read, and a drive can have thousands of files. */
  function folderNode(row, parent) {
    const li = el("li"), box = el("details"), ul = el("ul");
    box.append(el("summary", null, row.name), ul);
    box.addEventListener("toggle", async () => {
      if (!box.open || lists.has(row.path)) return;
      if (!moving) setText(note, "");
      try { fill(row.path, (await api.keyboardFiles(row.path)).rows, ul, row, parent); }
      catch (e) { box.open = false; setProblem(note, words(e)); }
    });
    li.append(box);
    return li;
  }
  /* Show the contents of a folder. The folders in it that were open stay open. */
  function fill(path, rows, ul, row, parent) {
    const tools = el("li", "file-do buttons");
    if (chosen && ul.contains(chosen.li)) chosen = null;
    const kept = new Map([...ul.children].filter((x) => x.dataset.path).map((x) => [x.dataset.path, x]));
    for (const p of [...lists.keys()]) if (p.startsWith(path + "5c") && !rows.some((r) => (p + "5c").startsWith(r.path + "5c"))) lists.delete(p);
    ul.replaceChildren(tools, ...rows.map((r) => {
      const li = r.folder ? kept.get(r.path) || folderNode(r, path) : fileNode(r, path);
      li.dataset.path = r.path;
      return li;
    }));
    if (!rows.length) ul.append(el("li", "file-none", "Empty"));
    lists.set(path, { ul, tools, row, parent });
    paintTools(path);
  }
  function paintTools(path) {
    const { tools, row, parent } = lists.get(path);
    if (!moving) tools.replaceChildren(...(row ? functions(row, parent) : []));
    else {
      const fits = row && row.takes && path !== moving.parent && !(path + "5c").startsWith(moving.row.path + "5c");
      tools.replaceChildren(...(fits ? [press("Move here", "secondary", () => move(path))] : []));
    }
    tools.hidden = !tools.childElementCount;
  }
  const paintAll = () => { for (const path of lists.keys()) paintTools(path); };

  /* One step on the keyboard. -> its answer, or null: the note says what the problem is */
  async function run(body, now) {
    if (busy) return null;
    busy = true;
    setText(note, now);
    drawer.setAttribute("aria-busy", "true");
    try {
      const r = await api.keyboardDo(body);
      for (const f of r.folders || []) {
        const at = lists.get(f.path);
        if (at) fill(f.path, f.rows, at.ul, at.row, at.parent);
      }
      if ((r.files || []).length) filesOf(r.files);           // the style of this song left its place: it can be sent again
      return r;
    } catch (e) {
      setProblem(note, words(e));
      return null;
    } finally {
      busy = false;
      drawer.removeAttribute("aria-busy");
    }
  }
  /* The focus goes to a file or folder, or to the folder that it was in. -> its name */
  function focusOn(folder, path) {
    const at = lists.get(folder), li = at && [...at.ul.children].find((x) => x.dataset.path === path);
    const target = li ? li.querySelector(".file-row, summary") : at && at.ul.parentElement.querySelector("summary");
    if (target) target.focus();
    return li ? li.querySelector(".file-name, summary").textContent : "";
  }

  async function copy(row) {
    copying = row.name;
    const r = await run({ do: "copy", path: row.path }, "Copying “" + row.name + "”…");
    copying = "";
    if (r) note.replaceChildren("“" + r.name + "” is in the folder “" + folderName(r.folder) + "”. ", press("Show in folder", "quiet", () => showFolder("keyboard", note)));
  }
  /* A new name for a file or a folder, or the name of a new folder: in the place of the functions */
  function askName(row, parent, fresh) {
    const box = row.folder ? lists.get(row.path).tools : chosen.li.querySelector(".file-do");
    const dot = row.folder ? 0 : row.name.lastIndexOf("."), end = dot > 0 ? row.name.slice(dot) : "";
    const form = el("form", "file-form"), label = el("label", "field-label", fresh ? "Name of the new folder" : "New name"), input = el("input", "text-field");
    input.type = "text";
    input.id = "file-name";
    input.maxLength = 50 - end.length;
    input.autocomplete = "off";
    input.spellcheck = false;
    input.value = fresh ? "" : row.name.slice(0, row.name.length - end.length);
    label.htmlFor = input.id;
    const go = el("button", "btn secondary", fresh ? "Make folder" : "Rename"), line = el("div", "buttons");
    const back = (focus) => {
      if (row.folder) paintTools(row.path); else box.replaceChildren(...functions(row, parent));
      if (focus && box.querySelector("button")) box.querySelector("button").focus();
    };
    line.append(go, press("Cancel", "quiet", () => back(true)));
    form.append(label, input, line);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const r = await run({ do: fresh ? "folder" : "rename", path: row.path, name: input.value }, fresh ? "Making the folder…" : "Renaming…");
      if (!r) return;
      const name = focusOn(fresh ? row.path : parent, r.path);
      setText(note, fresh ? "The folder “" + name + "” is on the keyboard." : "“" + row.name + "” is now “" + name + "”.");
    });
    form.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); back(true); } });
    box.replaceChildren(form);
    input.focus();
    input.select();
  }

  /* Move: as on the keyboard itself, the user opens the new folder and clicks "Move here". */
  function startMove(row, parent) {
    closeFile();
    moving = { row, parent };
    paintAll();
    note.replaceChildren("Open the new folder for “" + row.name + "”, then click “Move here”. ", press("Cancel", "quiet", () => { endMove(); setText(note, ""); focusOn(parent, row.path); }));
    note.querySelector("button").focus();
  }
  function endMove() {
    moving = null;
    paintAll();
  }
  async function move(to) {
    const { row } = moving, r = await run({ do: "move", path: row.path, to }, "Moving “" + row.name + "”…");
    if (!r) return;                                   // the user can choose another folder
    endMove();
    setText(note, "“" + row.name + "” is in its new folder.");
    focusOn(to, r.path);
  }

  /* Delete, with one question: the keyboard cannot bring it back (STATE-07). */
  let erasing = null;
  function askErase(row, parent) {
    erasing = { row, parent };
    const kind = row.folder ? "folder" : "file";
    setText($("erase-h"), "Delete “" + row.name + "”");
    setText($("erase-text"), (row.folder ? "The folder and all files in it are" : "The file is") + " deleted from the " + state.plugged.model + ". You cannot undo this.");
    setText($("erase-cancel"), "Keep " + kind);
    setText($("erase-confirm"), "Delete " + kind);
    openModal(erase, $("erase-cancel"));
  }
  closesWith(erase, $("erase-cancel"), () => closeModal(erase, drawer.querySelector(".file-do .btn:last-child") || $("plug-h")));
  $("erase-confirm").addEventListener("click", async () => {
    const { row, parent } = erasing;
    closeModal(erase, $("plug-h"));
    if (!await run({ do: "delete", path: row.path }, "Deleting “" + row.name + "”…")) return;
    setText(note, "“" + row.name + "” is deleted.");
    focusOn(parent, "");
  });

  async function show() {
    const mine = ++asked, box = $("drives");
    [chosen, moving, lists] = [null, null, new Map()];
    if (state.plugged) setText($("plug-h"), state.plugged.model);
    box.replaceChildren();
    setText(note, !state.plugged ? "The keyboard is not connected."
      : state.plugged.tested ? "Reading the keyboard…" : "Reading the keyboard. The first time, SongToMIDI tests it with its own small file. Your files do not change.");
    if (!state.plugged) return;
    let got = { drives: [], can: [], left: [] }, problem = "";
    try { got = await api.keyboardFiles(""); } catch (e) { problem = words(e); }
    if (mine !== asked) return;
    can = got.can;
    if (problem) setProblem(note, problem);
    else {
      const not = Object.keys(NAMES).filter((x) => !can.includes(x)).map((x) => NAMES[x]);
      setText(note, [not.length ? "SongToMIDI cannot do this on this keyboard: " + not.join(", ") + "." : "",
        got.left.length ? "“" + got.left.join("”, “") + "” from the test stays on the keyboard. You can delete it there." : ""].filter(Boolean).join(" "));
    }
    box.replaceChildren(...got.drives.map((d) => {
      const part = el("section", "drive"), head = el("div", "drive-head"), name = el("h3", null, d.name), ul = el("ul");
      name.id = "drive-" + d.name;
      part.setAttribute("aria-labelledby", name.id);
      head.append(name, el("span", "file-size num", size(d.free) + " free"));
      fill(d.path, d.rows, ul, null, "");
      part.append(head, ul);
      return part;
    }));
  }
  button.addEventListener("click", () => { show(); openModal(drawer, $("plug-h")); });
  closesWith(drawer, $("plug-close"), () => closeModal(drawer, button.hidden ? $("history-btn") : button));

  return {
    /* Another keyboard is on the cable, or none */
    changed: () => { if (drawer.open) show(); },
    /* How much of the file is here (per cent), while one is copied */
    copied: (part) => { if (copying && part) setText(note, "Copying “" + copying + "”… " + part + " %"); },
  };
} };
