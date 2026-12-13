#!/usr/bin/env node
/* Checks a built live pack with the SAME code the app uses (www/js/live180.js: check + merge).
   Usage: node scripts/validate_live_pack.js <pack.json> [db.json] [live180.js]
   Exit code 0 = the app would accept it and the merge works; 1 = it would be rejected (do not publish). */
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');
const root = path.resolve(__dirname, '..');
const packFile = process.argv[2] || path.join(root, 'www', 'data', 'live-pack.json');
const dbFile = process.argv[3] || path.join(root, 'www', 'data', 'db.json');
const jsFile = process.argv[4] || path.join(root, 'www', 'js', 'live180.js');
const noop = () => { };
const win = { FM: { newGame: noop, mgrName: noop, REAL_MGR: {}, mail: noop }, UI: { A: { newCareer: noop, ncClub: noop, startCareer: noop }, DB: null } };
win.window = win; win.document = { addEventListener: noop };
vm.createContext(win); vm.runInContext(fs.readFileSync(jsFile, 'utf8'), win, { filename: 'live180.js' });
const pack = JSON.parse(fs.readFileSync(packFile, 'utf8')), db = JSON.parse(fs.readFileSync(dbFile, 'utf8'));
const err = win.FM.live180Check(pack, db);
if (err) { console.error('REJECTED by the app check: ' + err); process.exit(1); }
const r = win.FM.live180Merge(pack, db);
if (!r || !r.db || !r.db.players.length) { console.error('merge produced nothing'); process.exit(1); }
console.log('OK: pack of ' + pack.dataAsOf + ' accepted for database ' + (db.meta && db.meta.built) + ' -> ' + JSON.stringify(r.stats) + ', ' + Object.keys(pack).length + ' sections, ' + fs.statSync(packFile).size + ' bytes');
