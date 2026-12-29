/* Tests of the window page in Chromium, with the example backend:

       python tools/build_test_page.py && node tools/page_test.cjs [part of a test name]

   It needs Playwright (npm install playwright). Each test gets a new page. A test changes answers of the example backend to make a
   problem: a slow answer, a failure, another window. A console error or a sideways scroll makes each test fail. */
"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");

const PAGE = "file://" + path.resolve(__dirname, "..", "dist", "SongToMIDI-window-test.html");
const tests = {};
const VIEW = (name) => `[data-view=${name}]:not([hidden]):not(.leaving)`;
const text = (p, id) => p.locator(id).innerText();

/* Changes functions of the example backend: patch(p, "start", "async () => { ... }"). `old` is the function before. */
const patch = (p, name, code) => p.evaluate(([n, c]) => {
  const x = window.SONGTOMIDI_EXAMPLE, old = x[n].bind(x);
  window.calls = window.calls || {};
  const now = new Function("old", "return " + c)(old);
  x[n] = (...a) => { (window.calls[n] = window.calls[n] || []).push(JSON.parse(JSON.stringify(a))); return now(...a); };
}, [name, code]);
const calls = (p, name) => p.evaluate((n) => (window.calls[n] || []).length, name);

async function openPast(p, title = "Africa") {
  await p.click("#history-btn");
  await p.locator(".past", { hasText: title }).getByRole("button", { name: "Open" }).click();
  await p.waitForFunction(() => !document.querySelector("#history").open);
}
const fileRow = (p, kind) => p.locator(".save-row", { has: p.locator("#save-" + kind) }).innerText();
const closed = (p, id) => p.waitForFunction((x) => !document.querySelector(x).open, id);
async function setKeyboard(p, name) {
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", name);
  await p.click("#settings-close");
  await closed(p, "#settings");
}
async function openStyle(p) {
  await openPast(p);
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
}
async function choose(p, words = "wonderwall") {
  await p.fill("#q", words);
  await p.click(".result >> nth=0");
  await p.waitForSelector("#quality .choice");
}
/* In the mixer: the switch of an instrument, and its part of the style (in the list of its sounds) */
const switches = (p, state = "") => p.locator(".strip-on input" + state);
async function partOf(p, row, value) {
  await p.locator(".yam-sound").nth(row).click();
  await p.waitForSelector("#yam-pick[open]");
  if (value) await p.selectOption("#yam-part", value);
  const now = await p.inputValue("#yam-part");
  await p.click("#yam-pick-close");
  await closed(p, "#yam-pick");
  return now;
}
const drawn = (p, selector) => p.$$eval(selector, (all) => all.map((c) => c.width > 0 && c.getContext("2d").getImageData(0, 0, c.width, c.height).data.some((x) => x > 0)));

tests["a song goes from the search to the saved file"] = async (p) => {
  await p.clock.install();
  await patch(p, "save", "(...a) => old(...a)");
  await p.fill("#q", "dreams");
  await p.clock.runFor(1500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  assert.match(await text(p, "#set-title"), /^Dreams/);
  await p.click("#make");
  await p.clock.runFor(1000);
  await p.waitForSelector(VIEW("making"));
  assert.match(await text(p, "#run-title"), /^Dreams/);
  const steps = new Set();
  for (let i = 0; i < 60 && !(await p.locator(VIEW("done")).count()); i++) {
    await p.clock.runFor(1000);
    if (!(await p.locator(VIEW("making")).count())) continue;
    steps.add(await text(p, "#now-phase"));
    assert.match(await text(p, "#now-ready"), /^Ready at about \d/, "the time of day went away");
  }
  assert.ok(steps.size > 5, "the test did not see the steps");
  await p.clock.runFor(1000);
  assert.match(await text(p, "#done-h"), /^Dreams/);
  assert.equal(await calls(p, "save"), 0, "nothing is saved by itself");
  assert.equal(await p.locator("#save-list input:checked").count(), 1);
  assert.equal(await p.locator("#final-lanes .lane").count(), 7);
  assert.ok((await drawn(p, "#final-lanes .roll")).every(Boolean), "a lane without its notes");
  assert.match(await text(p, "#removed-summary"), /^Left out: 73 notes$/);
  assert.equal(await p.locator("#show-folder").isHidden(), true);
  await p.click("#save");
  await p.clock.runFor(1000);
  assert.match(await fileRow(p, "midi"), /Saved/);
  assert.equal(await p.locator("#save").isHidden(), true);
  assert.equal(await p.evaluate(() => document.activeElement.id), "show-folder");
};

tests["Save as is on the right side, and above the tracks in a narrow window"] = async (p) => {
  const box = (at) => p.locator(at).boundingBox();
  await openPast(p);
  await p.waitForTimeout(350);                              // after the move from view to view
  let save = await box(".save"), tracks = await box(".done-cols .tracks");
  assert.ok(save.x >= tracks.x + tracks.width && save.y === tracks.y, "not next to the tracks");
  assert.equal(save.x + save.width, (await box("#again")).x + (await box("#again")).width, "not at the right edge");
  await p.focus("#again");
  await p.keyboard.press("Tab");
  assert.equal(await p.evaluate(() => document.activeElement.id), "removed-summary", "the Tab key does not follow the columns");
  await p.setViewportSize({ width: 1000, height: 720 });
  save = await box(".save"), tracks = await box(".done-cols .tracks");
  assert.ok(save.x === tracks.x && save.y + save.height <= tracks.y, "not above the tracks");
};

tests["the controls keep the colours of the page in a viewer with other colours"] = async (p) => {
  await openPast(p);
  const scheme = () => p.locator("#save-midi").evaluate((x) => [document.documentElement.dataset.scheme, getComputedStyle(x).colorScheme]);
  await p.evaluate(() => { document.documentElement.style.colorScheme = "dark"; });
  assert.deepEqual(await scheme(), ["light", "light"]);
  await p.emulateMedia({ colorScheme: "dark" });
  await p.waitForFunction(() => document.documentElement.dataset.scheme === "dark");       // the page hears of it a moment later
  await p.evaluate(() => { document.documentElement.style.colorScheme = "light"; });
  assert.deepEqual(await scheme(), ["dark", "dark"]);
};

const plug = (p, model) => p.evaluate((m) => window.SONGTOMIDI_EXAMPLE.plug(m), model);
tests["a keyboard that comes later gets the style with one click"] = async (p) => {
  await openPast(p);
  assert.equal(await p.locator("#plug-btn").isHidden(), true);
  assert.equal(await p.locator("#send-style").count(), 0);
  await plug(p, "PSR-SX720");
  await p.waitForSelector("#send-style");
  assert.equal(await text(p, "#plug-name"), "PSR-SX720");
  await p.waitForSelector("#save-style:checked");
  await p.click("#settings-btn");
  assert.equal(await text(p, "#set-plugged"), "PSR-SX720 is connected.");
  assert.ok(await p.locator("#set-keyboard").isHidden(), "the connected keyboard needs no choice");
  await p.click("#settings-close");
  await closed(p, "#settings");
  await patch(p, "keyboardSend", "(...a) => old(...a)");
  await p.click("#send-style");
  assert.equal(await text(p, "#send-style"), "Sending…");
  assert.ok(await p.isDisabled("#send-style"));
  await p.waitForFunction(() => document.querySelector("#save-note").textContent.startsWith("Sent. "));
  assert.match(await fileRow(p, "style"), /Sent/);
  assert.equal(await p.locator("#send-style").count(), 0);
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.selectOption("#yam-key", "2");
  await p.click("#yam-done");                                                                    // sending has one place: "Save as"
  await p.waitForSelector(VIEW("done"));
  await p.click("#send-style");
  await p.waitForFunction(() => document.querySelector("#save-note").textContent.startsWith("Sent. "));
  assert.equal(await p.evaluate(() => window.calls.keyboardSend[1][1].shift), 2);
  await plug(p, "");
  await p.waitForSelector("#plug-btn", { state: "hidden" });
};

tests["the first letter shows the 10 most-played songs, and a pasted link opens at once"] = async (p) => {
  await patch(p, "search", "() => new Promise(() => {})");                      // the internet does not answer
  await p.locator("#q").pressSequentially("b");
  await p.waitForFunction(() => document.querySelectorAll(".result").length === 10, null, { timeout: 500 });
  const titles = await textsOf(p, ".result-title");
  assert.ok(titles.includes("Billie Jean") && titles.every((x) => /^(The |A )?\W*b/i.test(x)), titles.join());
  await p.locator("#q").pressSequentially("ohem");
  await p.waitForFunction(() => document.querySelector(".result-title").textContent === "Bohemian Rhapsody", null, { timeout: 500 });
  await p.fill("#q", "");
  await p.evaluate(() => {
    const q = document.querySelector("#q");
    q.value = "https://open.spotify.com/track/3AJwUDP919kvQ9QcozQPxg?si=1";
    q.dispatchEvent(new window.InputEvent("input", { inputType: "insertFromPaste", bubbles: true }));
  });
  await p.waitForSelector(VIEW("quality"));
};

/* The file manager of the keyboard: a tile, a folder that opens with a double click, a choice in the menu of a right click */
const tile = (name) => `.tile:has(.tile-name:text-is("${name}"))`;
const textsOf = (p, selector) => p.locator(selector).allTextContents();
const place = (name) => `.side-place:has(span:text-is("${name}"))`;
const noteIs = (p, words) => p.waitForFunction((w) => document.querySelector("#plug-note").textContent.includes(w), words);
const folderIs = (p, name) => p.waitForSelector(`#files-path li:last-child:text-is("${name}")`);
async function openFiles(p) {
  await plug(p, "PSR-SX720");
  await p.click("#plug-btn");
  await folderIs(p, "STYLE");
}
async function openPlace(p, name) {
  await p.click(place(name));
  await folderIs(p, name);
}
async function openFolder(p, name) {
  await p.dblclick(tile(name));
  await folderIs(p, name);
}
async function choice(p, name, what) {
  await p.click(tile(name), { button: "right" });
  await p.click(`.menu-item:has(span:text-is("${what}"))`);
}

tests["the files of the keyboard are tiles in folders"] = async (p) => {
  await openFiles(p);
  assert.equal(await text(p, "#plug-h"), "PSR-SX720");
  assert.deepEqual(await textsOf(p, ".side-place"), ["Expansion", "MULTI PAD", "PLAYLIST", "REGIST", "SONG", "STYLE", "TEXT"]);
  assert.deepEqual(await textsOf(p, ".tile-name"), ["60s Shuffle.sty", "Take It Easy - Eagles.sty"], "each folder shows in one place");
  assert.equal(await text(p, "#plug-note"), "2 items");
  assert.match(await text(p, ".side-free"), /^1\.1.GB free$/);
  assert.ok(await p.isDisabled("#files-back"), "the places at the side are the top");
  await openPlace(p, "SONG");
  await openFolder(p, "MISC_IMP");
  assert.deepEqual(await textsOf(p, ".tile-name"), ["Old demo.mid"]);
  assert.equal((await textsOf(p, "#files-path li")).join("/"), "SONG/MISC_IMP");
  assert.equal(await text(p, ".side-place[aria-current]"), "SONG");
  await p.click("#files-back");                                  // Back goes to the folder above, not to the folder before
  await p.waitForSelector(tile("My waltz.mid"));
  await openPlace(p, "MULTI PAD");
  await p.waitForSelector("#files-empty:not([hidden])");
  await patch(p, "keyboardFiles", '() => Promise.reject(Object.assign(new Error("The keyboard did not answer."), { hint: "" }))');
  await p.click(place("STYLE"));
  await noteIs(p, "did not answer");
  assert.equal(await text(p, "#files-path li:last-child"), "MULTI PAD", "a click tries it again");
  await plug(p, "");
  await noteIs(p, "The keyboard is not connected.");
  await p.click("#plug-close");
  await closed(p, "#plug");
  assert.equal(await p.evaluate(() => document.activeElement.id), "history-btn");
};

tests["a right click on a tile copies, renames, moves and deletes files on the keyboard"] = async (p) => {
  await openFiles(p);
  assert.match(await text(p, "#files-hint"), /^Right-click a file/);
  await p.click(tile("60s Shuffle.sty"), { button: "right" });
  assert.deepEqual(await textsOf(p, ".menu-item > span:first-child"), ["Copy to computer", "Rename", "Move", "Delete…"]);
  await p.keyboard.press("Escape");
  assert.ok(await p.locator("#files-menu").isHidden() && await p.locator("#plug").evaluate((d) => d.open), "Escape closes only the menu");
  assert.equal(await p.locator("#files-do .btn").count(), 0, "each function is in one place");
  await p.locator(tile("60s Shuffle.sty")).press("Shift+F10");
  await p.waitForSelector("#files-menu:not([hidden])");
  await p.keyboard.press("Escape");
  await choice(p, "60s Shuffle.sty", "Copy to computer");
  await noteIs(p, "“60s Shuffle.sty” is in the folder “SongToMIDI”.");
  assert.equal(await p.locator("#plug-note .btn").textContent(), "Show in folder");
  await choice(p, "60s Shuffle.sty", "Rename");
  assert.equal(await p.inputValue("#file-name"), "60s Shuffle");
  await p.keyboard.press("Escape");
  assert.ok(await p.locator("#plug").evaluate((d) => d.open), "Escape closes only the name field");
  await p.keyboard.press("F2");
  await p.fill("#file-name", "Take It Easy - Eagles");
  await p.keyboard.press("Enter");
  await noteIs(p, "this name already");
  await p.click(tile("Take It Easy - Eagles.sty"));                                  // the old name stays
  await p.waitForSelector("#file-name", { state: "detached" });
  await choice(p, "60s Shuffle.sty", "Rename");
  await p.fill("#file-name", "Shuffle");
  await p.keyboard.press("Enter");
  await noteIs(p, "“60s Shuffle.sty” is now “Shuffle.sty”.");
  assert.match(await p.evaluate(() => document.activeElement.textContent), /^Shuffle\.sty/);
  const wide = await p.locator(".tile").first().evaluate((x) => x.offsetWidth);
  await p.click("#files-new");
  assert.deepEqual(await p.locator(".tile").evaluateAll((all) => [...new Set(all.map((x) => x.offsetWidth))]), [wide], "the new folder is as wide as the others");
  await p.fill("#file-name", "Mine");
  await p.locator("#files-room").click({ position: { x: 300, y: 300 } });            // a click next to it keeps the name
  await noteIs(p, "The folder “Mine” is on the keyboard.");
  await choice(p, "Shuffle.sty", "Move");
  await noteIs(p, "Open the new folder for “Shuffle.sty”");
  assert.ok(await p.isDisabled(".btn:text-is('Move here')"), "it is in this folder already");
  await openFolder(p, "Mine");
  await p.click(".btn:text-is('Move here')");
  await noteIs(p, "“Shuffle.sty” is in “Mine”.");
  assert.deepEqual(await textsOf(p, ".tile-name"), ["Shuffle.sty"]);
  await p.click("#files-back");
  await p.waitForSelector(tile("Mine"));
  await choice(p, "Mine", "Delete…");
  await p.waitForSelector("#erase-dialog[open]");
  assert.match(await text(p, "#erase-text"), /This deletes the folder and all files in it from the PSR-SX720/);
  await p.click("#erase-cancel");
  await closed(p, "#erase-dialog");
  assert.equal(await p.locator(tile("Mine")).count(), 1);
  await p.keyboard.press("Delete");
  await p.click("#erase-confirm");
  await noteIs(p, "“Mine” is deleted.");
  assert.equal(await p.locator(tile("Mine")).count(), 0);
  await p.click("#plug-close");
  await closed(p, "#plug");
};

tests["a change on the keyboard itself shows when the user comes back to the mouse"] = async (p) => {
  await openFiles(p);
  await patch(p, "keyboardFiles", "(...a) => old(...a)");
  const change = (where, bytes) => p.evaluate(([a, b]) => window.SONGTOMIDI_EXAMPLE.onKeyboard(a, b === "gone" ? undefined : b), [where, bytes]);
  await p.click(tile("60s Shuffle.sty"));
  await change("0:\\STYLE\\From the keyboard", null);
  await change("0:\\STYLE\\Take It Easy - Eagles.sty", "gone");
  await p.waitForTimeout(1200);
  const before = await calls(p, "keyboardFiles");
  await p.mouse.move(500, 300);
  await p.mouse.move(520, 320);
  await p.waitForSelector(tile("From the keyboard"));
  assert.equal(await calls(p, "keyboardFiles"), before + 1, "one look for one pause");
  assert.deepEqual(await textsOf(p, ".tile-name"), ["From the keyboard", "60s Shuffle.sty"]);
  assert.deepEqual(await textsOf(p, '.tile[aria-selected="true"] .tile-name'), ["60s Shuffle.sty"], "the selection stays");
  await openFolder(p, "From the keyboard");
  await change("0:\\STYLE\\From the keyboard", "gone");
  await p.waitForTimeout(1200);
  await patch(p, "keyboardFiles", "(path, calm) => (calm ? Promise.reject(Object.assign(new Error('gone'), { hint: '' })) : old(path))");
  await p.mouse.move(500, 300);
  await folderIs(p, "STYLE");                                     // this folder is gone: the one above it
};

tests["several files at once, with the mouse and with the keys"] = async (p) => {
  await openFiles(p);
  await p.keyboard.press("ArrowRight");
  await p.keyboard.press("Shift+ArrowLeft");
  assert.equal(await p.locator('.tile[aria-selected="true"]').count(), 2);
  assert.match(await text(p, "#plug-note"), /^2 items selected, 89.kB$/);
  await p.click(tile("60s Shuffle.sty"), { modifiers: ["Control"] });
  assert.deepEqual(await textsOf(p, '.tile[aria-selected="true"] .tile-name'), ["Take It Easy - Eagles.sty"]);
  await p.keyboard.press("Control+a");
  await p.dragAndDrop(tile("60s Shuffle.sty"), place("SONG"));                                 // both go to the folder where they are dropped
  await noteIs(p, "2 files are in “SONG”.");
  assert.equal(await p.locator(".tile").count(), 0);
  await openPlace(p, "SONG");
  await p.waitForSelector(tile("60s Shuffle.sty"));
  await p.click(tile("60s Shuffle.sty"));
  await p.click(tile("Take It Easy - Eagles.sty"), { modifiers: ["Shift"] });
  await p.keyboard.press("Delete");
  assert.equal(await text(p, "#erase-h"), "Delete 3 files");                                   // My waltz.mid is between them
  await p.click("#erase-cancel");
  await closed(p, "#erase-dialog");
};

tests["a keyboard that lets nobody change its files shows them, with no message"] = async (p) => {
  await plug(p, "PSR-SX720");
  await patch(p, "keyboardFiles", "async (path) => { const r = await old(path); return path ? r : Object.assign(r, { can: [] }); }");
  await p.click("#plug-btn");
  await folderIs(p, "STYLE");
  await p.click(tile("60s Shuffle.sty"), { button: "right" });
  assert.ok(await p.locator("#files-menu").isHidden() && await p.locator("#files-new").isHidden() && await p.locator("#files-hint").isHidden());
  assert.doesNotMatch(await text(p, "#plug-note"), /cannot/);
};

tests["the sounds change when a keyboard is connected, also in a list that is open"] = async (p) => {
  await openStyle(p);
  const sounds = () => textsOf(p, "#yam-near .pick-name");
  const mixer = await textsOf(p, ".yam-sound");
  await p.locator(".yam-sound").nth(1).click();
  await p.waitForSelector("#yam-all-part:not([hidden])");
  const before = await sounds();
  await plug(p, "PSR-SX720");
  await p.waitForFunction(() => /of the PSR-SX720$/.test(document.querySelector("#yam-all-h").textContent));
  const now = await sounds();
  assert.equal(now.length, 5);
  assert.notDeepEqual(now, before, "the 5 nearest sounds are the ones of the keyboard");
  await p.click("#yam-pick-close");
  await closed(p, "#yam-pick");
  assert.notDeepEqual(await textsOf(p, ".yam-sound"), mixer);
  assert.equal(await text(p, "#yam-note"), "The sounds are now the ones of the PSR-SX720.");
};

tests["a problem of the transfer shows, and the button is there again"] = async (p) => {
  await openPast(p);
  await plug(p, "PSR-SX720");
  await patch(p, "keyboardSend", '() => Promise.reject(Object.assign(new Error("The keyboard did not take the style. Try again."), { hint: "" }))');
  await p.click("#send-style");
  await p.waitForFunction(() => /did not take the style/.test(document.querySelector("#save-note").textContent));
  assert.equal(await text(p, "#send-style"), "Send to PSR-SX720");
  assert.ok(!(await p.isDisabled("#send-style")));
};

tests["the Quality view of a song from the history"] = async (p) => {
  await openPast(p, "Take It Easy");
  await p.click('.step[data-step="quality"]');
  await p.waitForSelector("#quality .choice");
  assert.equal(await text(p, "#set-title"), "Take It Easy");
  assert.equal(await p.locator("#make").isEnabled(), true);
  assert.equal(await p.locator("#quality .choice").count(), 4);
};

tests["a start that waits for the downloader ends when the user goes away"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "wonderwall");
  await p.clock.runFor(1500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  await patch(p, "start", '() => Promise.reject(Object.assign(new Error("SongToMIDI is updating."), { hint: "", code: "downloader" }))');
  await p.click("#make");
  await p.clock.runFor(100);
  assert.match(await text(p, "#make-note"), /starts by itself/);
  await p.clock.runFor(5100);
  assert.equal(await calls(p, "start"), 2, "it asks again by itself");
  await p.click('.step[data-step="song"]');
  await p.clock.runFor(12000);
  assert.equal(await calls(p, "start"), 2);
  assert.equal(await p.locator(VIEW("song")).count(), 1);
};

tests["a button that is off does not change under the pointer"] = async (p) => {
  await patch(p, "options", "() => new Promise(() => {})");
  await p.fill("#q", "wonderwall");
  await p.click(".result >> nth=0");
  await p.waitForSelector(VIEW("quality"));
  await p.mouse.move(5, 5);
  const fill = () => p.$eval("#make", (b) => getComputedStyle(b).backgroundColor), before = await fill();
  await p.hover("#make", { force: true });
  await p.waitForTimeout(250);
  assert.equal(await fill(), before);
};

tests["the search says nothing after the choice"] = async (p) => {
  await patch(p, "search", "() => new Promise(() => {})");
  await p.fill("#q", "wonderwall");
  await p.waitForFunction(() => document.querySelector("#search-message").textContent === "Searching…");
  await p.click(".result >> nth=0");
  await p.waitForSelector("#quality .choice");
  assert.equal(await p.$eval("#search-message", (m) => m.textContent), "");
};

tests["Listen goes on when the full list replaces the quick one"] = async (p) => {
  await patch(p, "search", "async (...a) => { await new Promise((r) => { window.goOn = r; }); return old(...a); }");
  await p.fill("#q", "wonderwall");
  await p.click(".listen >> nth=0");
  await p.waitForSelector('.listen[data-state="playing"]');
  await p.evaluate(() => window.goOn());
  await p.waitForFunction(() => /\d/.test(document.querySelector(".result-len").textContent) && document.querySelector(".result-len").dataset.length);
  assert.equal(await p.locator('.listen[data-state="playing"]').count(), 1);
};

tests["a graphics card or repair problem shows where the user is"] = async (p) => {
  await patch(p, "checkUpdate", '() => old().then((u) => ({ ...u, canInstall: true }))');
  await patch(p, "options", '(id) => old(id).then((o) => ({ ...o, hardware: { note: "SongToMIDI does not use your graphics card.", action: "gpu" } }))');
  await p.click("#settings-btn");
  await p.click("#update-btn");
  await p.waitForFunction(() => document.querySelector("#update-line").textContent.includes("newest"));
  await p.click("#settings-close");
  await closed(p, "#settings");
  await choose(p);
  await p.getByRole("button", { name: "Use graphics card" }).click();
  await p.waitForFunction(() => document.querySelector("#settings").open);
  assert.match(await text(p, "#update-line"), /cannot repair/);
  assert.equal(await p.getByRole("button", { name: "Use graphics card", includeHidden: true }).isEnabled(), true);
};

tests["the score sheet without its notation part, and from another view"] = async (p) => {
  await openStyle(p);
  const turn = async () => {
    await p.click("#settings-btn");
    await p.locator("#score-on").click();
    await p.click("#settings-close");
    await closed(p, "#settings");
  };
  await turn();
  await p.click('.step[data-step="making"]');
  await p.waitForSelector("#score:not([hidden]) svg");
  await p.evaluate(() => { window.Vex = undefined; });
  await turn();
  await turn();
  await p.waitForFunction(() => /did not load/.test(document.querySelector("#sheet-systems").textContent));
  await turn();
  assert.equal(await p.locator("#score").isHidden(), true);
};

tests["the recording and the style do not mix"] = async (p) => {
  await openStyle(p);
  await patch(p, "yamahaPiece", "(...a) => new Promise((r) => { setTimeout(() => r(old(...a)), 500); })");
  await patch(p, "yamahaSound", "(...a) => old(...a)");
  await p.click("#yam-play");
  await p.check("#yam-hear-song");
  await p.waitForSelector('.key[data-plays][data-piece="Main A"]');
  // The example backend makes each piece of the style with yamahaSound too, but the song is one recording
  assert.ok(await p.evaluate(() => window.calls.yamahaSound.some((x) => x[0] === "song")), "the recording plays");
};

const placeOfLine = (p) => p.evaluate(() => parseFloat(document.querySelector("#yam-line").style.left));
tests["from the style to the original song, and back, at the same place"] = async (p) => {
  await openStyle(p);
  await p.click("#yam-play");
  await p.waitForSelector('.key[data-plays][data-piece="Main A"]');
  await p.waitForTimeout(1600);
  for (const button of ["#yam-hear-song", "#yam-hear-style"]) {
    const before = await placeOfLine(p);
    await p.check(button);
    await p.waitForTimeout(300);
    const now = await placeOfLine(p);
    assert.ok(now > before && now < before + 1, `${button}: the line was at ${before} % and is at ${now} %`);
    assert.equal(await p.locator('.key[data-plays][data-piece="Main A"]').count(), 1);
  }
};

const waits = (p, name) => p.waitForSelector(`.key[data-waits][data-piece="${name}"]`);
const plays = (p, name) => p.waitForSelector(`.key[data-plays][data-piece="${name}"]`, { timeout: 15000 });
tests["the panel does what the keyboard does"] = async (p) => {
  await openStyle(p);
  assert.equal(await p.locator(".key[data-piece]:disabled").count(), 0, "each song fills all buttons");
  await p.evaluate(() => {                                       // the line under the panel says it when a fill plays
    window.fills = 0;
    new MutationObserver(() => { if (document.querySelector("#yam-now").textContent.startsWith("This is the fill")) window.fills++; }).observe(document.querySelector("#yam-now"), { childList: true, characterData: true, subtree: true });
  });
  await p.click('[data-piece="Intro 1"]');                       // the style stands still: only the lamps change
  await waits(p, "Main A");
  assert.equal(await p.getAttribute('[data-piece="Intro 1"]', "aria-pressed"), "true");
  assert.equal(await p.locator(".key[data-plays]").count(), 0);
  await p.click("#yam-play");                                    // START: the intro, then Main A
  await plays(p, "Intro 1");
  await plays(p, "Main A");
  await p.waitForTimeout(900);                                   // after the first beat: the change comes on the next bar line
  await p.click('[data-piece="Main B"]');
  await waits(p, "Main B");
  assert.equal(await p.locator('[data-piece="Main A"][data-plays][aria-pressed="true"]:not([data-waits])').count(), 1, "Main A is orange until it ends");
  await plays(p, "Main B");
  assert.equal(await p.evaluate(() => window.fills), 1, "AUTO FILL IN is on");
  assert.match(await text(p, "#yam-now"), /^Main B /);
  await p.click("#yam-autofill");
  await p.click('[data-piece="Main C"]');
  await plays(p, "Main C");
  assert.equal(await p.evaluate(() => window.fills), 1, "AUTO FILL IN is off");
  await p.click("#yam-acmp");
  assert.equal(await text(p, "#yam-now"), "ACMP is off: only the drums play.");
  await p.click("#yam-acmp");
  await p.click("#yam-play");                                    // STOP
  assert.equal(await p.locator(".key[data-plays], .key[data-waits]").count(), 0);
  assert.equal(await p.getAttribute('[data-piece="Main C"]', "aria-pressed"), "true", "the section stays chosen");
};

tests["an ending gets slower when its button is pressed again, then the Main is chosen"] = async (p) => {
  await openStyle(p);
  await patch(p, "yamahaPiece", "(...a) => old(...a)");
  await p.click("#yam-play");
  await plays(p, "Main A");
  await p.click('[data-piece="Ending 1"]');
  await plays(p, "Ending 1");
  await p.click('[data-piece="Ending 1"]');
  await p.waitForFunction(() => window.calls.yamahaPiece.some((a) => a[1] === "Ending 1" && a[4] > 0), null, { timeout: 5000 });
  await plays(p, "Ending 1");
  await p.waitForSelector(".key[data-plays]", { state: "detached", timeout: 20000 });
  assert.equal(await p.getAttribute('[data-piece="Main A"]', "aria-pressed"), "true");
  await p.click("#yam-sync");                                    // SYNC START waits; START/STOP starts
  assert.equal(await p.getAttribute("#yam-sync", "aria-pressed"), "true");
  await p.click("#yam-play");
  await plays(p, "Main A");
  assert.equal(await p.getAttribute("#yam-sync", "aria-pressed"), "false");
  await p.click("#yam-sync");                                    // while it plays: it stops and waits
  assert.equal(await p.locator(".key[data-plays]").count(), 0);
  assert.equal(await p.getAttribute("#yam-sync", "aria-pressed"), "true");
};

tests["an ending has the times that the song has there"] = async (p) => {
  await patch(p, "yamaha", "async (...a) => { const v = await old(...a), n = v.sections.find((s) => s.name === 'Ending 1').bars; "
    + "v.slows = { 'Ending 1': Array.from({ length: n + 1 }, (_, i) => i * 0.2) }; return v; }");
  await openStyle(p);
  await p.click('[data-piece="Ending 1"]');
  await p.click("#yam-play");
  const start = Date.now();
  await plays(p, "Ending 1");
  await p.waitForSelector(".key[data-plays]", { state: "detached" });
  assert.ok(Date.now() - start < 6000, "9 bars at the tempo of the style take much longer");
};

tests["a fill belongs to its Main"] = async (p) => {
  await openStyle(p);
  await p.click('[data-piece="Main B"]');
  await p.click("#yam-edit");
  await p.check("#yam-which-fill");
  assert.match(await text(p, "#yam-now"), /^Fill B: 1 bar$/);
  assert.equal(await p.locator('.key[data-piece="Main B"]').getAttribute("aria-pressed"), "true");
  await p.click("#yam-remove");                                  // only the fill
  assert.match(await text(p, "#yam-now"), /^Main B: /);
  await p.check("#yam-which-fill");
  assert.match(await text(p, "#yam-now"), /^Fill B: 1 bar$/);
  await p.click('[data-piece="Main B"]');
  await p.click("#yam-remove");                                  // both
  await patch(p, "yamahaKeep", "(c) => old(c)");
  await p.click('[data-piece="Main B"]');                        // both again
  await p.waitForFunction(() => (window.calls.yamahaKeep || []).length);
  assert.deepEqual(await p.evaluate(() => window.calls.yamahaKeep.pop()[0].sections.map((s) => s.name).filter((n) => n.endsWith("B"))), ["Main B", "Fill B"]);
};

tests["a change counts for the piece that waits"] = async (p) => {
  await openStyle(p);
  await p.click("#yam-play");
  await p.waitForSelector('.key[data-plays][data-piece="Main A"]');
  await patch(p, "yamahaPiece", "(...a) => old(...a)");
  await p.click('[data-piece="Ending 1"]');
  await switches(p, ":not(:checked)").first().click();
  await p.waitForSelector('.key[data-plays][data-piece="Ending 1"]', { timeout: 15000 });
  const sent = await p.evaluate(() => window.calls.yamahaPiece.filter((a) => a[1] === "Ending 1").map((a) => Object.values(a[0].parts).filter(Boolean).length));
  assert.equal(sent.pop(), await switches(p, ":checked").count());
  assert.equal(await p.locator('.key[data-waits]').count(), 0);
};

tests["a file chosen late does not replace an opened song"] = async (p) => {
  await patch(p, "pickFile", "() => new Promise((r) => { window.goOn = () => r(old()); })");
  await p.click("#open-file");
  await openPast(p);
  await p.evaluate(() => window.goOn());
  await p.waitForTimeout(500);
  assert.equal(await p.locator(VIEW("done")).count(), 1);
  assert.equal(await text(p, "#done-h"), "Africa");
};

tests["the notes of the tracks are there after the style page"] = async (p) => {
  await openStyle(p);
  await p.selectOption("#yam-key", "2");
  await p.waitForTimeout(400);                               // the style is kept with the song
  await openStyle(p);
  await p.click("#settings-btn");
  await p.locator('input[name="theme"][value="dark"]').check();
  await p.click("#settings-close");
  await closed(p, "#settings");
  await p.click('.step[data-step="making"]');
  await p.waitForTimeout(400);
  const all = await drawn(p, "#final-lanes .roll");
  assert.ok(all.length >= 5 && all.every(Boolean));
};

tests["the song opened last shows, also when its answer comes first"] = async (p) => {
  await patch(p, "yamaha", "() => { const wait = window.slow; window.slow = 0; return old().then((x) => new Promise((r) => { setTimeout(() => r(x), wait); })); }");
  await p.evaluate(() => { window.slow = 1200; });
  await openPast(p, "Africa");
  await openPast(p, "Take It Easy");
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.waitForTimeout(1300);
  assert.equal(await text(p, "#yam-h"), "Take It Easy");
  assert.equal(await p.locator(VIEW("yamaha")).count(), 1);
};

tests["two instruments in one part, and then not"] = async (p) => {
  await openStyle(p);
  const was = await partOf(p, 2);
  await partOf(p, 2, await partOf(p, 1));
  assert.match(await text(p, "#yam-shared"), / has 2 instruments/);
  const level = p.locator(".level input");                       // one part of the style has one level
  await level.nth(1).fill("20");
  assert.equal(await level.nth(2).inputValue(), "20");
  await partOf(p, 2, was);
  assert.equal(await p.$eval("#yam-shared", (x) => x.textContent), "");
};

tests["another window takes over"] = async (p) => {
  await openStyle(p);
  await p.click("#yam-play");
  await p.waitForSelector('.key[data-plays]');
  await p.click("#settings-btn");
  await patch(p, "ping", "async () => ({ ok: true, current: false })");
  await p.waitForSelector("#closed:not([hidden])", { timeout: 25000 });
  assert.equal(await p.locator('.key[data-plays]').count(), 0);
  assert.equal(await p.$eval("main", (m) => m.inert), true);
  assert.equal(await p.locator("dialog[open]").count(), 0);
};

tests["a failed run stays behind"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "fail");
  await p.clock.runFor(2500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  await p.click("#make");
  await patch(p, "run", '(...a) => window.lost-- > 0 ? Promise.reject(Object.assign(new Error("No answer."), { hint: "", gone: true })) : old(...a)');
  await p.evaluate(() => { window.lost = 4; });
  await p.clock.runFor(4000);
  assert.match(await text(p, "#now-note-wait"), /does not answer/);
  await p.clock.runFor(9000);
  assert.match(await text(p, "#problem-title"), /^YouTube did not let/);
  assert.equal(await p.$eval("#now-note-wait", (x) => x.textContent), "");
  await p.click('.step[data-step="song"]');
  await p.clock.runFor(1000);
  assert.equal(await p.locator('.step[data-step="making"]').isDisabled(), true);
};

tests["a question about a run closes with the run"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "fail");
  await p.clock.runFor(2500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  await p.click("#make");
  await p.clock.runFor(600);
  await p.evaluate(() => window.SongToMIDIAskClose());
  assert.equal(await p.$eval("#close-dialog", (d) => d.open), true);
  await p.clock.runFor(5000);
  assert.equal(await p.$eval("#close-dialog", (d) => d.open), false);
};

tests["a sound from the full list shows as chosen"] = async (p) => {
  await setKeyboard(p, "PSR-SX720");
  await openStyle(p);
  await p.click(".yam-sound >> nth=1");
  await p.waitForSelector("#yam-all .pick");
  await p.selectOption("#yam-all-group", { index: 3 });
  const row = p.locator("#yam-all .pick >> nth=6"), name = await row.locator(".pick-name").innerText();
  await row.locator("input").check();
  await p.click("#yam-pick-close");
  await p.waitForFunction(() => !document.querySelector("#yam-pick").open);
  assert.equal(await p.locator(".yam-sound >> nth=1").innerText(), name);
  await p.click(".yam-sound >> nth=1");
  await p.waitForSelector("#yam-all .pick");
  assert.equal(await p.locator("#yam-pick input:checked").count(), 1);
  assert.equal(await p.locator("#yam-pick .pick:has(input:checked) .pick-name").innerText(), name);
};

/* Each sound that starts: { at, offset } in seconds of the sound card, and each one that stops */
const listenIn = (p) => p.addInitScript(() => {
  window.sounds = [];
  const proto = AudioBufferSourceNode.prototype, { start, stop } = proto;
  proto.start = function (at = 0, offset = 0) { this.row = { at, offset, now: this.context.currentTime, stop: null }; window.sounds.push(this.row); return start.call(this, at, offset); };
  proto.stop = function (at = 0) { if (this.row) this.row.stop = at; return stop.call(this, at); };
});

tests["another sound starts at once while the style plays, and the style goes on"] = async (p) => {
  await listenIn(p);
  await p.reload();
  await setKeyboard(p, "PSR-SX720");
  await openStyle(p);
  await p.click("#yam-play");
  await p.waitForSelector('[data-piece="Main A"][data-plays]');
  await p.waitForTimeout(500);
  await p.click(".yam-sound >> nth=1");                          // the list of sounds opens, and the style goes on
  await p.waitForSelector("#yam-near .pick >> nth=3");
  await p.waitForTimeout(900);                                   // the nearest sounds are ready now
  assert.equal(await p.locator('[data-piece="Main A"][data-plays]').count(), 1);
  const before = await p.evaluate(() => window.sounds.length);
  await p.locator("#yam-near .pick >> nth=2").locator("input").check();
  await p.waitForFunction((n) => window.sounds.length > n, before);
  await p.waitForTimeout(300);
  const [first, more] = await p.evaluate((n) => [window.sounds.slice(0, n), window.sounds.slice(n)], before);
  assert.equal(more.length, 1, "only this instrument starts again");
  assert.ok(more[0].at - more[0].now < 0.05, "at once");
  const begins = first[0].at;                                    // the same place in the piece: the other instruments did not stop
  assert.ok(Math.abs(more[0].offset - (more[0].at - begins)) < 0.02, JSON.stringify([begins, more[0]]));
  assert.equal(first.filter((x) => x.stop !== null).length, 1);
  assert.equal(await p.locator('[data-piece="Main A"][data-plays]').count(), 1);
  // an instrument that is switched off, and on again
  await p.click("#yam-pick-close");
  await closed(p, "#yam-pick");
  await p.locator(".strip-on").first().click();
  await p.locator(".strip-on").first().click();
  await p.waitForTimeout(300);
  assert.equal(await p.locator('[data-piece="Main A"][data-plays]').count(), 1);
};

tests["the click with which the user comes back to the window counts"] = async (p) => {
  await openPast(p);
  const row = p.locator(".save-row", { has: p.locator("#save-midi") }), was = await p.isChecked("#save-midi"), at = await row.locator(".choice-name").boundingBox();
  await p.mouse.move(at.x + 5, at.y + 5);
  await p.mouse.down();
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await p.waitForTimeout(150);                                   // the answer about the files comes before the mouse button goes up
  await p.mouse.up();
  assert.equal(await p.isChecked("#save-midi"), !was);
};

tests["Save works one time, also when the window gets the focus in the meantime"] = async (p) => {
  await openPast(p);
  await patch(p, "save", "async (...a) => { await new Promise((r) => setTimeout(r, 800)); return old(...a); }");
  await p.click("#save");
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await p.waitForTimeout(200);
  await p.locator(".save-row", { has: p.locator("#save-lyrics") }).locator("input").click();
  assert.equal(await p.isDisabled("#save"), true);
  await p.waitForFunction(() => !document.querySelector("#save").hasAttribute("aria-busy"));
  assert.equal(await calls(p, "save"), 1);
};

tests["the notes stay when the lyrics come late"] = async (p) => {
  await p.click("#settings-btn");
  await p.locator("#score-on").click();
  await p.click("#settings-close");
  await closed(p, "#settings");
  await openPast(p);
  await patch(p, "lyrics", "async (...a) => { await new Promise((r) => setTimeout(r, 600)); return old(...a); }");
  await p.locator("#show-lyrics").check({ force: true });
  await p.locator("#show-notes").check({ force: true });
  await p.waitForTimeout(1500);
  assert.equal(await p.isChecked("#show-notes"), true);
  assert.equal(await p.isVisible("#sheet-lyrics"), false);
};

tests["one change after the other on the keyboard, also when its window closes"] = async (p) => {
  await openFiles(p);
  await patch(p, "keyboardDo", "async (...a) => { await new Promise((r) => setTimeout(r, 700)); return old(...a); }");
  await p.locator(".tile").first().click();
  await p.locator(".tile").last().click({ modifiers: ["Shift"] });
  await p.locator(".tile").last().click({ button: "right" });
  await p.click(".menu-item:has-text('Copy to computer')");
  await p.waitForTimeout(100);
  assert.equal(await p.locator(".side-place:not(:disabled)").count(), 0);
  await p.click("#plug-close");
  await closed(p, "#plug");
  await p.click("#plug-btn");
  await p.waitForFunction(() => document.querySelector("#plug-note").textContent.includes("are in the folder"));
  assert.equal(await calls(p, "keyboardDo"), 2);
  assert.ok(await p.locator("#files-hint").isVisible());
};

tests["each control changes under the pointer"] = async (p) => {
  const looks = async (selector, part = "") => {
    const x = p.locator(selector).first();
    await x.scrollIntoViewIfNeeded();
    const look = () => x.evaluate((e, q) => { const c = getComputedStyle(q ? e.querySelector(q) : e); return [c.backgroundColor, c.borderColor, c.color, c.filter].join(); }, part);
    await p.mouse.move(2, 400);
    await p.waitForTimeout(200);
    const before = await look();
    await x.hover();
    await p.waitForTimeout(60);
    assert.notEqual(await look(), before, selector);
  };
  await looks(".brand");
  await p.locator("#q").blur();
  await looks("#q");
  await p.fill("#q", "wonderwall");
  await p.waitForSelector(".result .listen");
  await looks(".result .listen");
  await openPast(p);
  await looks(".save-row:has(input:checked)");
  await looks(".save-row:not(:has(input:checked))");
};

tests["only the user's own choice of a sound is kept"] = async (p) => {
  await setKeyboard(p, "PSR-SX720");
  await openStyle(p);
  await patch(p, "save", "(c) => old(c)");
  await p.click(".yam-sound >> nth=2");
  await p.waitForSelector("#yam-all .pick");
  await p.selectOption("#yam-all-group", { label: "E.Guitar" });
  const row = p.locator("#yam-all .pick", { hasText: "50sVintageAmp" }).first();
  await row.locator("input").check();
  await p.click("#yam-pick-close");
  await p.click("#yam-done");
  await p.waitForSelector(VIEW("done"));
  await p.uncheck("#save-midi");
  await p.check("#save-style");
  await p.click("#save");
  await p.waitForFunction(() => (window.calls.save || []).length === 1);
  assert.deepEqual(await p.evaluate(() => [window.calls.save[0][0].kinds, Object.values(window.calls.save[0][0].choice.chosen)]), [["style"], ["8/41/4"]]);
  await p.waitForTimeout(400);                                   // the choice is there again when the song opens again
  await openPast(p, "Take It Easy");
  await p.waitForSelector(VIEW("done"));
  await openStyle(p);
  assert.equal(await p.locator(".yam-sound >> nth=2").innerText(), "50sVintageAmp");
};

tests["the page says which chord an intro and an ending need"] = async (p) => {
  await openStyle(p);
  await p.click('[data-piece="Main A"]');                        // the band follows the chords of the player
  assert.equal(await text(p, "#yam-now"), "Main A is the verse without drums. It repeats until you press another button.");
  for (const name of ["Intro 1", "Ending 1"]) {
    await p.click(`[data-piece="${name}"]`);
    assert.match(await text(p, "#yam-now"), /Hold [A-G]\S* with your left hand\.$/);
  }
};

tests["the last keyboard of two quick changes counts, also from the Saved view"] = async (p) => {
  await openPast(p);
  await patch(p, "yamaha", "() => { const wait = window.slow; window.slow = 0; return old().then((x) => new Promise((r) => { setTimeout(() => r(x), wait); })); }");
  await p.evaluate(() => { window.slow = 600; });
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "PSR-SX720");
  await p.waitForFunction(() => (window.calls.yamaha || []).length === 1);
  await p.selectOption("#set-keyboard", "Genos2");
  await p.waitForTimeout(900);
  await p.click("#settings-close");
  await closed(p, "#settings");
  assert.equal(await p.locator("#step-style").isHidden(), true, "no style was made yet");
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  assert.equal(await text(p, "#yam-for"), "With the sounds of the Genos2");
};

tests["the files that the user chooses"] = async (p) => {
  await openPast(p);
  await patch(p, "save", "(...a) => old(...a)");
  const saved = (kind) => p.waitForFunction((k) => /Saved/.test(document.querySelector("#save-" + k).closest(".save-row").textContent), kind);
  await setKeyboard(p, "PSR-SX720");
  await p.check("#save-style");
  await p.waitForFunction(() => /The accompaniment for the PSR-SX720/.test(document.querySelector("#save-style").closest(".save-row").textContent));
  assert.equal(await text(p, "#save"), "Save files");
  await p.click("#save");
  await saved("style");
  await saved("midi");
  assert.deepEqual(await p.evaluate(() => window.calls.save[0][0].kinds), ["midi", "style"]);
  assert.equal(await p.locator("#way-app").isHidden(), true);
  await p.check("#save-app");                                    // one more file: Save is the main action again
  assert.equal(await text(p, "#save"), "Save file");
  assert.equal(await p.locator("#show-folder").isHidden(), true);
  await p.click("#save");
  await saved("app");
  for (const [button, drawer, file] of [["way-app", "to-app", /\(Yamaha\)\.mid$/], ["way-keyboard", "to-keyboard", /\.sty$/]]) {
    await p.click("#" + button);
    await p.waitForSelector(`#${drawer}[open]`);
    assert.match(await text(p, drawer === "to-app" ? "#app-file" : "#keyboard-file"), file);
    await p.click(`#${drawer}-close`);
    await closed(p, "#" + drawer);
    assert.equal(await p.evaluate(() => document.activeElement.id), button);
  }
  await setKeyboard(p, "Genos2");                                // the style on the disk is for the other keyboard
  await p.waitForFunction(() => !document.querySelector("#save").hidden);
  assert.match(await fileRow(p, "style"), /The accompaniment for the Genos2/);
  assert.doesNotMatch(await fileRow(p, "style"), /Saved/);
  assert.match(await fileRow(p, "midi"), /Saved/);
  await p.click("#change-folder");                               // another folder: the files are still in the first one
  await p.waitForFunction(() => /Saved in SongToMIDI/.test(document.querySelector("#save-midi").closest(".save-row").textContent));
  assert.equal(await text(p, "#save"), "Save files");
};

tests["a style that changed after the last save"] = async (p) => {
  await setKeyboard(p, "PSR-SX720");
  await openStyle(p);
  await p.click("#yam-done");
  await p.waitForSelector(VIEW("done"));
  await p.click("#save");
  await p.waitForSelector("#show-folder:not([hidden])");
  assert.match(await fileRow(p, "style"), /Saved/);
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.selectOption("#yam-key", { index: 1 });
  await p.click("#yam-done");
  await p.waitForSelector("#save:not([hidden])");
  assert.doesNotMatch(await fileRow(p, "style"), /Saved/);
  await p.click("#save");                                        // the style with the change
  await p.waitForSelector("#show-folder:not([hidden])");
};

tests["a failed save shows its problem also when the window gets the focus in the meantime"] = async (p) => {
  await openPast(p);
  await patch(p, "save", "() => new Promise((_, no) => { setTimeout(() => no(Object.assign(new Error('The disk is full.'), { hint: '' })), 500); })");
  await p.click("#save");
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await p.waitForFunction(() => /disk is full/.test(document.querySelector("#save-note").textContent));
  assert.equal(await p.evaluate(() => document.activeElement.id), "save");
};

/* Two clicks at the same place, `ms` apart: the second one finds what the first one opened */
async function twice(p, selector, ms = 150) {
  const b = await p.locator(selector).first().boundingBox(), x = b.x + b.width / 2, y = b.y + Math.min(b.height / 2, 30);
  await p.mouse.move(x, y);
  await p.mouse.down();
  await p.mouse.up();
  await p.waitForTimeout(ms);
  await p.mouse.down({ clickCount: 2 });
  await p.mouse.up({ clickCount: 2 });
}

tests["a double click is one click: it chooses nothing on the next page"] = async (p) => {
  await choose(p, "dreams");
  const usual = await p.locator("#quality .choice input:checked").inputValue();
  for (const nth of [0, 1, 2]) {
    for (const ms of [60, 150, 250]) {
      await p.click('.step[data-step="song"]');
      await p.waitForSelector(VIEW("song") + " .result");
      await p.waitForTimeout(600);                                    // the click on the step is another click
      await twice(p, `.result >> nth=${nth}`, ms);
      await p.waitForSelector(VIEW("quality"));
      await p.waitForSelector("#quality .choice input:checked");
      assert.equal(await p.locator("#quality .choice input:checked").inputValue(), usual, `result ${nth + 1}, ${ms} ms`);
      assert.equal(await p.locator(VIEW("quality")).count(), 1, "the second click went on");
    }
  }
  await p.waitForTimeout(600);
  await twice(p, "#settings-btn");
  await p.waitForTimeout(500);
  assert.equal(await p.locator("#settings").evaluate((d) => d.open), true, "Settings closed again");
  await p.click("#settings-close");
  await closed(p, "#settings");
  await openPast(p);
  await patch(p, "openFolder", "(...a) => old(...a)");
  await p.waitForSelector("#save:not([hidden])");
  await twice(p, "#save");
  await p.waitForSelector("#show-folder:not([hidden])");
  assert.equal(await calls(p, "openFolder"), 0, "Save file also showed the folder");
  await p.waitForTimeout(600);
  await p.click("#show-folder");
  assert.equal(await calls(p, "openFolder"), 1);
};

tests["a file window that is open already gives no message"] = async (p) => {
  const busy = "async () => { throw Object.assign(new Error('The window to choose a file or a folder is open already.'), { code: 'dialog' }); }";
  await patch(p, "pickFile", busy);
  await p.click("#open-file");
  assert.equal(await text(p, "#search-message"), "");
  await openPast(p);
  await patch(p, "pickFolder", busy);
  await p.click("#change-folder");
  assert.equal(await p.locator("#folder-typed").isHidden(), true);
};

tests["a double click removes one song"] = async (p) => {
  await p.click("#history-btn");
  await p.locator(".past").first().getByRole("button", { name: "Remove" }).dblclick({ delay: 20 });
  await p.waitForTimeout(400);
  assert.equal(await p.locator(".past").count(), 1);
  await p.getByRole("button", { name: "Undo" }).click();
  await p.waitForFunction(() => document.querySelectorAll(".past").length === 2);
};

tests["one of two files cannot be saved"] = async (p) => {
  await openPast(p);
  await patch(p, "save", "async (job) => Object.assign(await old(Object.assign({}, job, { kinds: ['midi'] })), { problem: 'SongToMIDI could not save the sheet music.' })");
  await p.check("#save-score");
  await p.click("#save");
  await p.waitForFunction(() => /could not save the sheet music/.test((document.querySelector("#save-note[role=alert]") || {}).textContent));
  assert.match(await fileRow(p, "midi"), /Saved/);
  assert.equal(await text(p, "#save"), "Save file");
  assert.equal(await p.locator("#save").isEnabled(), true);
  assert.equal(await p.evaluate(() => document.activeElement.id), "save");
};

tests["a saved file that the user moved"] = async (p) => {
  await openPast(p);
  await p.click("#save");
  await p.waitForSelector("#show-folder:not([hidden])");
  await p.waitForTimeout(600);                                    // sooner, it is the second press of a double click
  await patch(p, "run", "(...a) => old(...a).then((s) => { s.final.files.forEach((f) => { f.name = f.folder = ''; }); return s; })");
  await patch(p, "openFolder", "() => Promise.reject(Object.assign(new Error('The file is not in its folder any more. Save it again.'), { hint: '' }))");
  await p.click("#show-folder");
  await p.waitForSelector("#save:not([hidden])");
  assert.doesNotMatch(await fileRow(p, "midi"), /Saved/);
  assert.match(await text(p, "#save-note"), /Save it again/);
};

tests["the result of the song before is not a step of the next song"] = async (p) => {
  await openPast(p);
  assert.match(await text(p, "[data-step=making]"), /Save/);
  await p.click("[data-step=song]");
  await choose(p);
  assert.equal(await p.locator("[data-step=making]").isDisabled(), true);
  assert.match(await text(p, "[data-step=making]"), /Convert/);
  await openPast(p);                                             // it is in the history
  assert.equal(await p.evaluate(() => new Promise((r) => { setTimeout(() => r(document.activeElement.id), 300); })), "done-h");
};

tests["the steps to the keyboard name the file of this song"] = async (p) => {
  await setKeyboard(p, "PSR-SX720");
  for (const title of ["Take It Easy", "Africa"]) {
    await openPast(p, title);
    await p.click("#save");
    await p.click("#way-keyboard");
    await p.waitForSelector("#to-keyboard[open]");
    assert.match(await text(p, "#keyboard-file"), new RegExp("^" + title + ".*\\.sty$"));
    await p.click("#to-keyboard-close");
    await closed(p, "#to-keyboard");
  }
};

tests["a file that cannot be saved"] = async (p) => {
  await openPast(p);
  await patch(p, "save", "async () => { throw Object.assign(new Error('SongToMIDI could not save the file (Permission denied).'), { hint: '' }); }");
  await p.click("#save");
  await p.waitForFunction(() => document.querySelector("#save-note").textContent.includes("Permission denied"));
  assert.equal(await p.locator("#save").isEnabled(), true);
  assert.equal(await p.locator("#show-folder").isHidden(), true);
};

tests["a folder that the user types"] = async (p) => {
  await openPast(p);
  await patch(p, "pickFolder", "async () => ({ unsupported: true })");
  await patch(p, "checkFolder", '(f) => (f.startsWith("/") ? old(f) : Promise.reject(Object.assign(new Error("Type the full path."), { hint: "" })))');
  await p.click("#change-folder");
  await p.fill("#folder-input", "Music");
  await p.press("#folder-input", "Enter");
  await p.waitForFunction(() => document.querySelector("#folder-help").textContent === "Type the full path.");
  await p.fill("#folder-input", "/home/me/Music");
  await p.click("#folder-use");
  await p.waitForFunction(() => document.querySelector("#folder-path").textContent === "/home/me/Music");
  assert.equal(await p.locator("#folder-typed").isHidden(), true);
};

tests["a keyboard after I do not have one, and two quick choices"] = async (p) => {
  await setKeyboard(p, "none");
  await openPast(p);
  assert.equal(await p.locator("#save-style, #save-app").count(), 0);
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "PSR-SX720");
  await p.waitForSelector("#save-style", { state: "attached" });
  await p.selectOption("#set-keyboard", "Genos2");
  await p.waitForTimeout(80);
  await p.selectOption("#set-keyboard", "PSR-SX920");
  await p.waitForTimeout(600);
  assert.match(await p.$eval("#save-style", (x) => x.closest(".save-row").textContent), /PSR-SX920/);
  assert.equal(await p.isChecked("#save-style"), true, "the owner of a keyboard gets its style without a search for it");
};

tests["an instrument that shares its part goes back to it"] = async (p) => {
  await patch(p, "yamaha", "() => old().then((x) => { const a = x.tracks.filter((t) => t.part && !t.drums); a[1].part = a[0].part; window.pair = [a[0], a[1]].map((t) => t.id); return x; })");
  await openStyle(p);
  const [first, second] = await p.evaluate(() => window.pair), row = (id) => p.evaluate((x) => [...document.querySelectorAll(".yam-sound")].findIndex((b) => b.id === "yam-sound-" + x), id);
  const before = await partOf(p, await row(first));
  assert.equal(await partOf(p, await row(second)), before);
  for (const on of [false, true]) await p.locator("#yam-on-" + second).setChecked(on, { force: true });
  assert.equal(await partOf(p, await row(second)), before);
};

tests["the level sliders"] = async (p) => {
  await openStyle(p);
  await patch(p, "yamahaLoud", "(...a) => new Promise((r) => { setTimeout(() => r(old(...a)), 400); })");
  await patch(p, "yamahaKeep", "(c) => old(c)");
  const level = p.locator(".level input"), number = p.locator(".level output"), auto = await number.nth(0).innerText();
  assert.equal(await p.locator("#yam-levels").isHidden(), true);
  assert.equal(await level.nth(0).getAttribute("aria-valuetext"), auto + ", automatic");
  assert.deepEqual([...new Set(await number.allInnerTexts())], ["100"], "equally loud instruments have equal sliders");
  assert.ok((await p.locator(".strip-where").allInnerTexts()).some((x) => x.startsWith("Only in Main C")), "where an instrument plays");
  await p.click('[data-piece="Main B"]');                        // an answer is on its way when the user moves the slider
  await level.nth(0).focus();
  for (let i = 0; i < 2; i++) await p.keyboard.press("ArrowDown");         // the keys go step by step, also next to the automatic level
  assert.equal(await number.nth(0).innerText(), String(auto - 2));
  await level.nth(1).fill("110");
  await p.waitForTimeout(800);
  assert.deepEqual([await number.nth(0).innerText(), await number.nth(1).innerText()], [String(auto - 2), "110"]);
  const kept = await p.evaluate(() => window.calls.yamahaKeep.pop()[0].levels);
  assert.equal(Object.keys(kept).length, 2);
  // the mouse finds the automatic level again
  const box = await level.nth(0).boundingBox(), x = box.x + 14 + ((auto - 1) / 126) * (box.width - 28);
  await p.mouse.move(x - 60, box.y + box.height / 2);
  await p.mouse.down();
  await p.mouse.move(x - 40, box.y + box.height / 2);
  assert.notEqual(await number.nth(0).innerText(), auto);
  await p.mouse.move(x + 3, box.y + box.height / 2);
  await p.mouse.up();
  assert.equal(await number.nth(0).innerText(), auto);
  await p.click("#yam-levels");
  assert.equal(await p.locator("#yam-levels").isHidden(), true);
  assert.equal(await level.nth(1).getAttribute("aria-valuetext").then((t) => t.endsWith(", automatic")), true);
  // an instrument that is off has no sound and no level
  const rows = await level.count();
  await switches(p, ":checked").first().click();
  assert.equal(await level.count(), rows - 1);
};

tests["the live levels move in each motion mode, for the style and for the original song"] = async (p) => {
  await p.emulateMedia({ reducedMotion: "reduce" });              // "Animation effects" is off in Windows
  await openStyle(p);
  const most = () => p.evaluate(async () => {                     // the longest bar of each instrument in a second
    const out = [], bars = [...document.querySelectorAll("#yam-strips .level-now")];
    for (let i = 0; i < 20; i++) {
      bars.forEach((x, k) => { out[k] = Math.max(out[k] || 0, new DOMMatrix(getComputedStyle(x).transform).a); });
      await new Promise((r) => { setTimeout(r, 50); });
    }
    return out;
  });
  await p.click('[data-piece="Main B"]');
  await p.click("#yam-play");
  await p.waitForTimeout(700);
  assert.ok((await most()).filter((x) => x > 0.2).length >= 3, "the style");
  await p.locator("#yam-hear-song").check({ force: true });
  await p.waitForTimeout(1200);
  assert.ok((await most()).filter((x) => x > 0.2).length >= 3, "the original song");
  await p.click("#yam-play");
  assert.deepEqual([...new Set(await most())], [0]);
};

tests["the mouse over a part of the song does not cover its waveform"] = async (p) => {
  await openStyle(p);
  await p.waitForTimeout(300);
  // how many points of a picture are clearly darker or lighter than the background
  const seen = (picture) => p.evaluate(async (data) => {
    const image = document.createElement("img"), canvas = document.createElement("canvas");
    image.src = "data:image/png;base64," + data;
    await image.decode();
    [canvas.width, canvas.height] = [image.width, image.height];
    const c = canvas.getContext("2d");
    c.drawImage(image, 0, 0);
    const { data: d } = c.getImageData(0, 0, image.width, image.height);
    let n = 0;
    for (let i = 0; i < d.length; i += 4) n += Math.abs(d[i] - d[0]) > 10;
    return n;
  }, picture.toString("base64"));
  const parts = p.locator(".yam-block:not(:disabled):not([data-on])");
  for (let i = 0; i < await parts.count(); i++) {
    const box = await parts.nth(i).boundingBox(), clip = { x: box.x + 4, y: box.y + 30, width: box.width - 8, height: box.height - 32 };
    await p.mouse.move(2, 2);
    const before = await seen(await p.screenshot({ clip }));
    await p.mouse.move(box.x + box.width / 2, box.y + 10);
    await p.waitForTimeout(50);
    const after = await seen(await p.screenshot({ clip }));
    assert.ok(before > 8 && after > 0.8 * before, `part ${i}: ${after} of ${before} points of the waveform`);
  }
};

tests["the song is on top, the buttons of the keyboard under it, then the mixer"] = async (p) => {
  await openStyle(p);
  const top = await p.evaluate(() => ["yam-song", "panel", "yam-now", "yam-strips"].map((id) => document.getElementById(id).getBoundingClientRect().top));
  assert.deepEqual([...top].sort((a, b) => a - b), top);
  for (const [name, words] of [["Intro 2", /^Intro II plays 2 bars\. Then Main A starts\. Hold /], ["Ending 2", /^Ending II plays 2 bars, with the last chord of the song\. Then the style stops\. Hold /],
    ["Ending 3", /^Ending III plays 9 bars, with the last chord of the song\. /], ["Break", /^Break is one bar with a short stop\. Then /]]) {
    await p.click(`[data-piece="${name}"]`);
    assert.match(await text(p, "#yam-now"), words);
  }
  // a button that the user removed, and the buttons that need the keys of the instrument, say so; they do not play
  await p.click("#yam-edit");
  await p.click('[data-piece="Intro 2"]');
  await p.click("#yam-remove");
  await p.click("#yam-edit");
  await p.click('[data-piece="Intro 2"]', { force: true });      // for a screen reader it is not available
  assert.match(await text(p, "#yam-now"), /^This style has no Intro II\./);
  for (const [key, word] of [['[data-only="ots"]', "OTS LINK"], ['[data-only="stop"]', "SYNC STOP"], ["#yam-sync", "SYNC START"]]) {
    await p.click(key);
    assert.ok((await text(p, "#yam-now")).startsWith(word + ": on the keyboard,"));
    assert.equal(await p.getAttribute(key, "aria-pressed"), "true", "its lamp is on");
  }
  assert.equal(await p.locator(".key[data-plays]").count(), 0);
  // a button acts when it goes down, and stays down while the mouse holds it
  const cap = () => p.$eval('[data-piece="Main C"] .cap', (x) => x.getBoundingClientRect().top), before = await cap();
  await p.hover('[data-piece="Main C"]');
  await p.mouse.down();
  assert.equal(await p.getAttribute('[data-piece="Main C"]', "aria-pressed"), "true");
  await p.waitForTimeout(200);
  const down = await cap() - before;
  assert.equal(Math.round(down), 2, "a short way, as on the keyboard");
  await p.mouse.up();
  await p.waitForTimeout(300);
  assert.ok(Math.abs(await cap() - before) < 0.5, "it comes up again");
};

tests["the lyrics with chords"] = async (p) => {
  await openPast(p);
  await patch(p, "lyrics", "(...a) => old(...a)");
  await p.waitForTimeout(300);
  assert.equal(await calls(p, "lyrics"), 0, "nothing goes to the internet before the user wants the lyrics");
  await p.click("#open-lyrics");
  await p.waitForSelector(".lyric-line");
  assert.equal(await text(p, "#score-h"), "Lyrics with chords");
  assert.equal(await p.locator("#score-show").isHidden(), true, "the score sheet is off: there is nothing to choose");
  const over = () => p.$eval(".lyric-line .lyric-chord", (x) => [x.textContent, x.getBoundingClientRect().bottom <= x.nextSibling.getBoundingClientRect().top + 1]);
  assert.deepEqual(await over(), ["G", true]);
  assert.equal(await p.evaluate(() => {                          // a chord after the last word is as high as the others
    const box = document.querySelector("#sheet-lyrics").cloneNode();
    document.querySelector("#sheet-lyrics").after(box);
    window.SongToMIDILyrics(box, { parts: [{ name: "Verse", lines: [{ cells: [["G", "down by the river"], ["D", ""]] }] }] });
    const [a, b] = [...box.querySelectorAll(".lyric-chord")].map((c) => Math.round(c.getBoundingClientRect().top));
    box.remove();
    return a - b;
  }), 0);
  // another key on the style page
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.selectOption("#yam-key", "2");
  await p.click("[data-step=making]");
  await p.waitForFunction(() => document.querySelector(".lyric-line .lyric-chord").textContent === "A");
  assert.match(await text(p, "#sheet-facts"), /^A major, /);
  // with the score sheet: the user chooses, and a problem brings the notes back
  await p.click("#settings-btn");
  await p.locator("#score-on").setChecked(true, { force: true });
  await p.click("#settings-close");
  await closed(p, "#settings");
  await p.waitForSelector("#score-show:not([hidden])");
  assert.equal(await p.locator("#open-lyrics").count(), 0, "the score sheet has this choice");
  await p.check("#show-notes");
  await p.waitForSelector("#sheet-systems svg");
  assert.equal(await p.locator("#sheet-lyrics").isHidden(), true);
  await patch(p, "lyrics", "() => Promise.reject(Object.assign(new Error('LRCLIB has no lyrics with times for this song.'), { hint: '' }))");
  await p.locator("#show-lyrics").click();
  await p.waitForFunction(() => /no lyrics/.test(document.querySelector("#score-note").textContent));
  assert.equal(await p.isChecked("#show-notes"), true);
};

tests["the lyrics go to the keyboard"] = async (p) => {
  await openPast(p);
  await plug(p, "PSR-SX720");
  await patch(p, "keyboardSend", "(...a) => old(...a)");
  await p.click("#send-lyrics");
  assert.equal(await text(p, "#send-lyrics"), "Sending…");
  assert.equal(await text(p, "#send-style"), "Send to PSR-SX720");
  await p.waitForFunction(() => /Text Viewer/.test(document.querySelector("#save-note").textContent));
  assert.match(await fileRow(p, "lyrics"), /Sent/);
  assert.equal(await p.locator("#send-lyrics").count(), 0);
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.selectOption("#yam-key", "2");                         // the chords are others now
  await p.click("#yam-done");
  await p.click("#send-lyrics");
  await p.waitForFunction(() => /Text Viewer/.test(document.querySelector("#save-note").textContent));
  assert.deepEqual(await p.evaluate(() => window.calls.keyboardSend.map((a) => a[0])), ["lyrics", "lyrics"]);
};

tests["a style without letters, and the last step of a button"] = async (p) => {
  await openStyle(p);
  await p.click("#yam-edit");
  for (const x of ["A", "B", "C", "D"]) { await p.click(`[data-piece="Main ${x}"]`); await p.click("#yam-remove"); }
  await p.click("#yam-edit");
  await p.click('[data-piece="Intro 1"]');
  assert.equal(await text(p, "#yam-now"), "Intro I plays 4 bars. Hold G with your left hand.");
  await p.click("#yam-edit");
  await p.click('[data-piece="Intro 1"]');
  await p.focus("#yam-shorter");
  while (await p.locator("#yam-shorter").isEnabled()) await p.keyboard.press("Enter");
  assert.equal(await p.evaluate(() => document.activeElement.id), "yam-longer");
};

tests["no motion with Motion off, and times without 60 minutes"] = async (p) => {
  await p.click("#settings-btn");
  await p.locator('input[name="motion"][value="off"]').check();
  await p.click("#settings-close");
  await closed(p, "#settings");
  await patch(p, "options", "(id) => old(id).then((o) => { [3580, 7190, 59.7, 5400].forEach((s, i) => { o.qualities[i].seconds = s; }); return o; })");
  await patch(p, "preview", "() => new Promise(() => {})");
  await p.fill("#q", "wonderwall");
  await p.click(".listen >> nth=0");
  assert.equal(await p.$eval(".busy", (x) => getComputedStyle(x).animationName), "none");
  await p.click(".result >> nth=0");
  await p.waitForSelector("#quality .choice");
  const times = (await p.locator(".choice-time").allInnerTexts()).map((x) => x.replace(/\u00a0/g, " "));
  assert.deepEqual(times, ["about 1 h 0 min", "about 2 h 0 min", "about 1 min", "about 1 h 30 min"]);
};

for (const [width, height] of [[320, 640], [768, 380], [1280, 720], [2560, 1440]]) {
  tests[`each view fits in ${width} x ${height}`] = async (p) => {
    await p.setViewportSize({ width, height });
    const fits = async (where) => {
      await p.waitForTimeout(350);                            // after the move from view to view
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "sideways scroll: " + where);
    };
    await fits("song");
    await choose(p);
    await fits("quality");
    await openStyle(p);
    await fits("style");
    await p.click("#yam-edit");
      await fits("style, all open");
    await p.click('.step[data-step="making"]');
    await fits("saved");
    await p.click("#open-lyrics");
    await p.waitForSelector(".lyric-line");
    await fits("lyrics");
  };
}

(async () => {
  const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
  const names = Object.keys(tests).filter((x) => new RegExp(process.argv[2] || "").test(x)), failed = [];
  async function run(name) {
    const p = await browser.newPage({ viewport: { width: 1280, height: 720 } }), errors = [];
    p.setDefaultTimeout(9000);
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    try {
      await p.goto(PAGE);
      await p.waitForFunction(() => /\d/.test(document.querySelector("#version").textContent));
      await tests[name](p);
      assert.deepEqual(errors, []);
      console.log("ok      " + name);
    } catch (e) {
      failed.push(name);
      console.log("FAILED  " + name + "\n        " + String(e.message).split("\n").slice(0, 12).join("\n        ") + (errors.length ? "\n        " + errors.join("\n        ") : ""));
    }
    await p.close();
  }
  const line = async () => { while (names.length) await run(names.shift()); };
  const count = names.length;
  await Promise.all([line(), line(), line(), line()]);
  await browser.close();
  console.log(`${count - failed.length} of ${count} page tests passed`);
  process.exit(failed.length ? 1 : 0);
})();
