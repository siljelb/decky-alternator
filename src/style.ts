/** Steam supplies the title bar, footer legends and sizing. Scope every rule to
 * the fullscreen route so closing Alternator leaves the rest of Steam untouched. */
export const style = /* css */ `
.tu {
  --accent: #7de3ee;
  --edge: #ffffff1f;
  --muted: #abc3d1;
  --gutter: clamp(1rem, 4vw, 6rem);
  --header: var(--basicui-header-height, 40px);
  margin-top: var(--header);
  height: calc(100% - var(--header));
  display: flex;
  flex-direction: column;
  background: radial-gradient(ellipse at 30% 0, #16384b, #0e1a29 62%);
  color: #f1f7fa;
  font-size: clamp(14px, 1.3vw, 24px);
}
.tu .tu-body {
  overflow-y: auto;
  flex: 1;
  padding: 1.2em var(--gutter) 5em;
  scroll-padding-block: 1em 5em;
  scrollbar-width: thin;
}
.tu .tu-nav, .tu .tu-row, .tu .tu-brand {
  display: flex;
  align-items: center;
  gap: .7em;
}
.tu .tu-nav {
  border-bottom: 1px solid var(--edge);
  background: #0816228c;
  padding: 0 var(--gutter);
  gap: .35em;
}
.tu .tu-brand { font-weight: 800; font-size: 1.07em; letter-spacing: .15em; margin-right: 2.6em; }
.tu .tu-brand svg { color: var(--accent); font-size: 1.85em; }
.tu .tu-end { margin-left: auto; color: var(--muted); text-overflow: ellipsis; white-space: nowrap; overflow: hidden; }
.tu button, .tu .tu-tab, .tu .tu-game, .tu .tu-entry, .tu .tu-row > div.DialogButton {
  width: auto;
  min-width: 0;
  border: none;
  border-radius: .3em;
  padding: .58em 1.12em;
  line-height: 1.4;
  font-size: 1em;
  background: #30465a;
  color: #f6fbff;
  box-shadow: none;
  transition: background .12s, color .12s;
  text-shadow: none;
}
.tu :is(button,.DialogButton):disabled { opacity: .5; }
.tu .tu-tab { padding: 1.05em 1.1em; background: none; border-radius: 0; color: var(--muted); }
.tu .tu-current { color: var(--accent); box-shadow: inset 0 -3px var(--accent); }
.tu .tu-hero {
  background: linear-gradient(115deg,#123445,#216787);
  background-size: cover;
  background-position: center;
  border-radius: .65em;
  box-shadow: 0 8px 24px #0003;
  margin-bottom: 1.5em;
}
.tu .tu-shade {
  background: linear-gradient(90deg,#07151ff5,#081927c9 36%,#08192714 88%),linear-gradient(0deg,#0613208c,transparent 65%);
  padding: clamp(1.4em, 3.7vw, 4em);
  min-height: 25vh;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  border-radius: inherit;
}
.tu .tu-select { width: min(100%, 22em); margin-bottom: 1em; }
.tu .tu-row { flex-wrap: wrap; }
.tu .tu-meta, .tu h3 {
  font-size: .85em;
  text-transform: uppercase;
  color: var(--accent);
  font-weight: 700;
  letter-spacing: .1em;
  margin: 0;
}
.tu h1 { font-size: 3em; line-height: 1.05; margin: .22em 0 .55em; letter-spacing: -.03em; }
.tu h2, .tu p { margin: 0; }
.tu p, .tu small { color: var(--muted); line-height: 1.5; }
.tu small { display: block; font-size: .88em; margin-top: .2em; }
.tu .tu-error { color: #ffc993; margin-bottom: .65em; }
.tu .tu-grid {
  display: grid;
  gap: .8em;
  margin-top: .6em;
  grid-template-columns: repeat(auto-fit, minmax(13em, 1fr));
}
.tu .tu-grid > * { width: 100%; text-align: left; overflow-wrap: anywhere; }
.tu .tu-game { padding: 1em 1.25em; background: #ffffff0b; border: 1px solid var(--edge); }
.tu .tu-active { color: var(--accent); background: #19516a; box-shadow: inset 3px 0 var(--accent); }
.tu .tu-row .tu-primary { background: var(--accent); color: #042434; font-weight: 700; }
.tu .tu-stack, .tu .tu-box { display: flex; flex-direction: column; gap: .85em; overflow-wrap: anywhere; }
.tu .tu-box { padding: 1.3em; background: #ffffff08; border: 1px solid var(--edge); border-radius: .6em; }
.tu code { padding: .6em; background: #071724; font-size: .9em; }
.tu .tu-grow { flex: 1; min-width: 0; }
.tu .tu-entry {
  display: flex;
  gap: 1em;
  align-items: center;
  text-align: left;
  width: 100%;
  background: #ffffff0f;
}
.tu .tu-entry small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tu .tu-source { text-align: right; font-size: .86em; color: var(--accent); }
.tu .tu-mod { padding: 4px 0; border-bottom: 1px solid rgba(255,255,255,.08); }
.tu .tu-mod small { color: #9fb1bb; }
.tu .tu-mod > button { flex: none; width: auto; }
.tu .tu-icon {
  width: 3em;
  height: 3em;
  border-radius: .4em;
  background: #1a5067;
  display: grid;
  place-items: center;
  color: white;
}
.tu :is(button,.DialogButton,.tu-entry,.tu-game,.tu-tab,.tu-primary):is(:focus,:hover,.gpfocus) {
  background: white !important;
  color: #0b2335 !important;
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.tu :is(:hover,:focus,.gpfocus):is(.tu-game,.tu-entry) :is(small,.tu-source) { color:#2c4755; }
@media(max-width:900px) {
  .tu .tu-brand { margin-right: .6em; }
  .tu .tu-tab { padding: .9em .65em; }
  .tu .tu-end { display:none; }
}
`;
