# Poke Wars — Project Context / Handoff

> **For the AI receiving this file:** read everything before answering. It summarizes the project, the user, their working preferences, what is done, what is broken, and what is left. If this document conflicts with the actual code, **the code wins** — tell the user about the discrepancy.
> **Always reply to the user in Brazilian Portuguese.** Code identifiers, models and file names stay as they are.

---

## 1. Working with this user

### 1.1 Profile
- Comfortable with VSCode.
- Experience with programming logic and basic **C and Java** syntax.
- Started the project knowing no Python or Django; now has a working Django project but is still learning.

### 1.2 Preferences
1. Deliver content **in parts**, step by step, not all at once.
2. **Code file names in English** (e.g. `services.py`, not `servicos.py`). Note: existing model/field names mix Portuguese and English (see section 6, item 7).
3. Tone: didactic, patient, no unexplained jargon.

### 1.3 Goals
- Complete personal project: front-end + back-end.
- Well documented.
- Deployed somewhere (not done yet).
- Code on GitHub (already set up).

---

## 2. Product

**Poke Wars** is a Pokémon web game built with **Python + Django**, using data from **PokeAPI** (https://pokeapi.co/).

Original idea: 1v1 and 2v2 battles with Pokémon-universe rules. It grew to include: player accounts, Pokédex (all species up to Gen 9), **gacha-style capture** (random IVs, rarities), "My Team" page, **retro** visual style with music/sound effects, official-style **moves** (learnsets via PokeAPI), and **battles** (in progress).

- **Networking decision:** the user chose Django with **turn-based play over HTTP, no Channels/WebSocket**.
- **Database:** **PostgreSQL** (chosen on purpose over SQLite to learn something market-relevant). Local DB name: `pokemon_war`. Config via `.env` (git-ignored): `SECRET_KEY`, `DEBUG`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`.

---

## 3. Stack and repo structure

**Stack:** Python, Django 6.1.1, PostgreSQL (`psycopg2-binary` 2.9.13), `requests` 2.34.2, `python-dotenv` 1.2.3. Front-end: Django templates + custom CSS/JS (no JS framework).
There is **no `requirements.txt`**; versions above were read from the `venv/` folder in the zip.

```
Projeto_Poke_Wars/
├── manage.py
├── core/                  # settings, root urls, wsgi/asgi
├── jogadores/             # accounts + player profile
│   ├── models.py          # PerfilJogador (OneToOne User) + post_save signal that auto-creates it
│   ├── forms.py           # RegistrationForm (UserCreationForm)
│   ├── views.py           # register_view
│   └── urls.py            # /registrar/, /entrar/, /sair/
├── pokedex/               # species, captures, gacha, moves
│   ├── models.py          # EspeciePokemon, PokemonCapturado, Move, EspecieMovimento
│   ├── gacha.py           # IV rolling + rarity calculation
│   ├── services.py        # capturar_pokemon, obter_golpes_por_nivel, equipar_golpes_iniciais
│   ├── pokeapi_client.py  # PokeAPI calls (requests)
│   ├── views.py           # pokedex_list, gacha_view, my_pokemons, delete_filtered_captures, pokemon_detail
│   ├── management/commands/popular_pokedex.py, popular_movimentos.py
│   └── migrations/ (0001, 0002_evolucoes, 0003_move_...)
├── battles/               # battle engine (IN PROGRESS)
│   ├── type_chart.py      # type effectiveness + STAB
│   ├── stats.py           # HP/stat formulas by level
│   ├── damage.py          # check_hit + use_move (damage calc)
│   ├── combatant,py       # ⚠️ WRONG NAME (comma instead of dot) — should be combatant.py
│   └── models/views/admin/tests  # empty boilerplate
├── templates/base.html
└── static/ (css/, js/site.js, img/charizard.gif + blastoise.gif, audio/*.mp3)
```
The zip also has a leftover `db.sqlite3` (unused, git-ignored) and `venv/` (must not be committed).

### 3.1 Routes
| URL | View | Name | Login |
|---|---|---|---|
| `/` | `pokedex_list` | `home`, `pokedex_list` | no |
| `/capturar/` | `gacha_view` | `gacha` | yes |
| `/meus-pokemons/` | `my_pokemons` | `my_pokemons` | yes |
| `/meus-pokemons/deletar/` | `delete_filtered_captures` (POST) | same | yes |
| `/meus-pokemons/<id>/` | `pokemon_detail` | `pokemon_detail` | yes |
| `/registrar/` `/entrar/` `/sair/` | register / login / logout | — | — |
| `/inicial/` | `choose_starter_view` | `choose_starter` | yes |
| `/loja/` · `/loja/comprar/<id>/` (POST) | `shop_view` · `buy_item_view` | `shop` · `shop_buy` | yes |
| `/loja/pokelure/<id>/ativar/` (POST) | `activate_lure_view` | `activate_lure` | yes |
| `/pvp/` · `/pvp/desafiar/` · `/pvp/desafio/<id>/<aceitar\|recusar\|cancelar>/` | PvP lobby / challenge (`battles/pvp_views.py`) | `pvp_lobby` … | yes |
| `/admin/` | Django admin | — | superuser |

### 3.2 Layers
`Template` → `views.py` → `services.py / gacha.py / battles/*` (business logic) → `models.py` (ORM) → PostgreSQL. `pokeapi_client.py` is the external-integration layer, used by management commands (not by views).

---

## 4. Business rules

### 4.1 Rarities
Six tiers: `comum`, `incomum`, `raro`, `epico`, `lendario`, `mitico`.

**Species rarity** (based on official-game catch difficulty, `calcular_raridade_especie` in `pokedex/gacha.py`): `is_mythical` → mítico; `is_legendary` → lendário; else `difficulty = 1 - capture_rate/255`: ≥0.90 épico, ≥0.65 raro, ≥0.45 incomum, else comum.

**IV rarity (per stat)**: IV rolled 0–31 independently for HP, Atk, Def, SpAtk, SpDef, Speed. 100% (31) mítico; 90–99% lendário; 80–89% épico; 65–79% raro; 50–64% incomum; <50% comum. **Overall rarity** of a captured Pokémon = same scale applied to the **mean** of the 6 IVs.

### 4.2 Capture (current gacha)
`capturar_pokemon(perfil, especie_id)` creates a `PokemonCapturado`, rolls IVs, equips starting moves. Species is chosen uniformly at random (`order_by('?')`) — **no rarity weighting yet**. **8-second per-player cooldown**, enforced server-side via Django cache.

### 4.3 Moves
`Move` + `EspecieMovimento` (learnset: species + move + level), imported from PokeAPI (level-up only, lowest level across game versions). Equipped moves = **the 4 most recent learnset moves up to current level** (fallback: first 4 if none).

### 4.4 Stats (`battles/stats.py`)
HP: `(2*base + iv) * level // 100 + level + 10`. Other stats: `(2*base + iv) * level // 100 + 5` (no EVs/nature).

### 4.5 Damage (`battles/damage.py`)
Official base-damage formula × modifier (STAB × type effectiveness × random 0.85–1.0 × crit 1.5 at 1/24, weather, screens, terrain...). All 751 moves have their Gen 9 effect (or fail when they need abilities/items/switching): see changelog "Motor de golpes completo".

---

## 5. What is done

**Infra:** venv, Django project, Git/GitHub, PostgreSQL + `pokemon_war` DB, initial migration, `.env` config.

**`jogadores`:** `PerfilJogador` + auto-create signal; register (auto-login), login, logout; admin registered, superuser created and admin tested.

**`pokedex`:** models + migrations applied; `popular_pokedex` imported **1025 species** (types, base stats, sprite, capture_rate, legendary/mythical flags, rarity); `popular_movimentos` imported all moves and learnsets; `gacha.py`/`services.py`/`capturar_pokemon` tested (shell + admin); moves equipped on existing Pokémon and confirmed.

**Front-end** (mostly built via VSCode chat; "almost done"): base layout/routes/static wired; Pokédex and "My Team" with filters (name/type/rarity; team also min/max level); Pokémon detail page (sprite, species, types, rarity, level, capture date, 6 stats with base/IV/IV rarity/computed value, mean rarity); Mythic cards with RGB-gradient border/background/label; capture animation (Pokéball opens, silhouettes for 5s, per-rarity effects: purple confetti Épico, yellow rays Lendário, extra RGB suspense Mítico), suspense music + reveal audio; background music persisting across pages (partial navigation); **Auto Capture** mode; preview + **bulk delete** by rarity filter (species and/or overall IV), scoped to the authenticated user; responsive and respects reduced-motion.
- 🟡 Planned loading screen: **Charizard left breathing fire (red line), Blastoise right breathing water (blue line)**, lines meeting as the site loads. GIFs exist in `static/img/`. **Ask the user whether it was implemented.**

**Resolved incident (`evolucoes`):** an evolution attempt via VSCode chat was reverted in code but left an orphan NOT NULL `evolucoes` column in the DB → HTTP 500 on capture. Fixed with a fake migration; the field is back in the model as a counter (`PositiveSmallIntegerField(default=0)`).

**`battles`:** ✅ `type_chart.py` (18 types + STAB) tested and confirmed. 🟡 `stats.py`, `damage.py`, `combatant,py` (dataclasses `Combatant`/`BattleMove`, `combatant_from_captured`, `combatant_from_species` with default wild IV 15) exist, but **there is no record they were tested** — treat as drafts to review with the user. Agreed next step: **damage engine (step "6.3")**.

---

## 6. Known problems

1. ~~`battles/combatant,py` wrong name~~ ✅ renamed to `combatant.py` (2026-12-01).
2. **Local DB out of sync with code:** `createsuperuser` on the user's PC (local Postgres) failed with NOT NULL column **`boosts_captura`** in `jogadores_perfiljogador`. That column **does not exist** in the zip (`PerfilJogador` has only `usuario`, `data_criacao`). The local DB likely came from another version (probably a reverted "boosts" attempt via VSCode chat, same pattern as `evolucoes`). ✅ Resolved 2026-12-01: the user's PC now has a fresh `pokemon_war` DB (migrate + populate commands run by the user).
3. ~~No `requirements.txt` / `.env.example`~~ ✅ added. Still no `README.md`.
4. ~~`ALLOWED_HOSTS = []`; no `STATIC_ROOT`~~ ✅ 2026-12-03: settings vêm do `.env` (modelo em `.env.example`). Falta só servir os estáticos no deploy (WhiteNoise ou o serviço).
5. Cooldown do gacha e limites de pedidos usam o cache: em produção com vários workers use `CACHE_BACKEND=db` + `manage.py createcachetable`.
6. ~~No automated tests~~ ✅ `battles/tests.py` + `pokedex/tests.py` (93 tests, `python manage.py test battles pokedex jogadores`).
7. Names mix Portuguese (`jogadores`, `pokedex`, `EspeciePokemon`, `movimentos_atuais`) and English (`battles`, `services.py`, `Combatant`). Ask whether to standardize.
8. VSCode-chat edits caused two migration/column desyncs (`evolucoes`, `boosts_captura`). Recommend frequent Git commits before big changes and checking `makemigrations`/`migrate` at each step.

---

## 7. Roadmap

### 7.1 Game loop redesign (decided, not implemented)
The current gacha becomes the **wild-Pokémon encounter** system (no longer instant capture). Before player-vs-player battles, build **wild battles** that reward finding rare Pokémon without overshadowing the existing gacha.

**Items/economy**
- **Pokéballs** (several rarities): rarer = higher catch chance.
- **Pokelures** (several rarities, work like incense): rarer = higher odds of high rarity/IV encounters. Each lasts a number of rolls, **inversely proportional to rarity** (comum = 100 uses … mítica = 15). **Only 1 active at a time**, can be swapped anytime.
- **Coins:** earned by winning battles; buy pokéballs/pokelures.
- Old gacha (instant capture) stays as an alternative but now **costs coins** (plus cooldown).

**Battle flow**
- On meeting a wild Pokémon: **manual** battle (strategy + pokéballs) or **auto** battle (stat-based simulation).
- Reuse the existing **rarity filters** (species/IV) so the player configures when to auto-fight vs. fight manually.
- Team: **manual pick** or **auto-select** button (best-stat Pokémon).
- Auto battle uses **stat sum + Pokémon types + current move types** (real effectiveness; e.g. Normal/Fighting can't hit Ghost, Ghost can).
- **Loss with active pokelure** (whole team faints): lose the pokelure, then a **cooldown** before activating another.
- Fainted Pokémon **heal over time (free)** or **instantly for coins**.
- Pokémon **gain XP even when losing** (avoids a weak-team death loop).
- **Starter:** one-time choice, **any region**, good stats.

**User decisions (2026-12-02)**
- Team of up to 6; the **player sets the entry order** (next one enters when one faints).
- Auto battle = existing `simulate_battle` (real engine). Player can set an **auto-stop by wild rarity** to switch to manual battle.
- Auto capture: player chooses **which wild rarities get a pokéball** and **which ball type per rarity**.
- Catch chance = (capture_rate/255) × ball bonus × (1 − ⅔ × HP fraction), min 1%. Failed capture: default = can retry while the battle goes on (confirm in phase 3).
- **New players start with no Pokémon** and must pick a starter (mandatory). Existing players don't get one.
- Fainted = **unusable until healed at the Pokémon Center** (free over time or instant for coins). HP otherwise not carried between battles.
- **Approved values:** win vs. wild = (10 + wild level/2) × species-rarity multiplier (comum 1, incomum 1.5, raro 2, épico 3, lendário 5, mítico 8); loss/flee 0. Pokéballs comum→mítica: price 20/50/120/300/800/3000, catch bonus ×1/1.5/2/3/4/guaranteed. Pokelures: uses 100/75/50/35/25/15, price 150/300/600/1200/2500/5000. Instant gacha 100 coins + 8 s cooldown. Heal: free after 10 min or instant for 20 + 1/level coins. Lure cooldown after a loss: 10 min. New player: 200 coins + 10 common pokéballs.
- Phases (one thread each): 1 coins+inventory+shop+paid gacha · 2 starter · 3 wild encounter with random IVs + pokéballs · 4 team + faint + Pokémon Center · 5 pokelures · 6 auto battle + filters + team auto-select.

### 7.2 Battle engine (`battles/`)
Review/test `stats.py`, `damage.py`, `combatant.py`; continue step **6.3 damage engine**; then turn order (speed + move priority), battle loop, wild AI, auto simulation, status moves; finally 1v1/2v2 player battles (turn-based over HTTP).

### 7.3 Leveling/evolution ✅ done (see changelog)
Next: when items/shop exist, make stone/trade/friendship evolutions use their real trigger (stored in `Evolucao`) instead of the alternative level.

### 7.4 Remaining front-end
Loading screen (Charizard × Blastoise); new pages: inventory/shop, starter choice, team selection, battle screen, active pokelure and coin display.

### 7.5 Quality and delivery
`README.md`, `requirements.txt`, `.env.example`; architecture docs (layer/data-flow diagram); basic automated tests (gacha, services, type_chart, damage); **deploy** (service **not chosen yet**; consider cost and PostgreSQL) with production settings (`DEBUG=False`, `ALLOWED_HOSTS`, `STATIC_ROOT`, env-based `SECRET_KEY`, security).

---

## 8. Suggested first steps
1. Greet the user, say you read the handoff, and **confirm the real current state** (has anything changed since this doc?).
2. Fix the local DB problem (`boosts_captura`) and rename `combatant,py` → `combatant.py`.
3. Make a Git **commit** of the current state.
4. Resume **step 6.3 (damage engine)** and write the first test in `battles/tests.py`.

## 9. Useful links
Django docs (tutorial, Models/QuerySet, Authentication, management commands, testing, deployment checklist): https://docs.djangoproject.com/ · PokeAPI: https://pokeapi.co/docs/v2 · Bulbapedia (damage, stats, IVs, types): https://bulbapedia.bulbagarden.net · Python dataclasses: https://docs.python.org/3/library/dataclasses.html

## 10. Changelog (keep each entry short)

**Working rules (from the user):** changes are made locally in the VS Code folder; the user runs every `git commit` themselves (Claude only says when one is due); the user runs the `popular_*` commands themselves; after each finished task, add a short entry here.

**2026-12-01/02**
- **Setup:** Python 3.15 (Python Install Manager, not on PATH) → `venv/` in the project; `requirements.txt`, `.env.example`, `.vscode/settings.json`. Fresh DB.
- **Fixes:** `combatant.py` rename; `popular_movimentos` maps PokeAPI `physical/special` → `fisico/especial` (+ data migration `pokedex/0004`); `site.js` forms posted to the current page (`submitter.formAction` bug) → fixed (also fixed logout/delete); detail page stats added the level twice → now uses `battles/stats.py`.
- **Battle engine:** `battle.py` (turn order by priority/speed, AI, `run_turn`, `simulate_battle`); battles saved in the DB (`Battle`, `BattleParticipant`, `BattleAction`, PvP-ready: turn resolves when every side has chosen); `services.py` (start wild battle, choose move, flee).
- **Battle screen:** `/batalha/...` (BATALHAR button on the Pokémon detail page, "Batalha" in the menu); HP bars, 4 moves, turn log; per-type attack animations (CSS) + retro sounds (Web Audio) in `static/js/battle-fx.js`.
- **Audio:** cries (`EspeciePokemon.cry_url`, command `popular_cries`) on capture and for the enemy at battle start; battle music `static/audio/dpp-trainer.mp3` (volume halved); site music pauses during cries/battle and fades back after the battle ends. Volumes: `ATTACK_VOLUME` (battle-fx.js), `BATTLE_VOLUME` (site.js).
- **XP/levels:** `battles/experience.py`: XP = base_exp × enemy level / 7 (loser gets 1/3, fleeing 0); "medium fast" curve (level N = N³ XP); level up learns new moves. `PokemonCapturado.experiencia`, `EspeciePokemon.experiencia_base` (command `popular_experiencia`); XP bar on the detail page.
- **Full moves:** PP + Struggle; stat stages (−6..+6); paralysis/burn/poison/sleep/freeze; drain, recoil, healing, multi-hit, flinch, high crit; the 37 variable-power moves (`battles/variable_power.py`); AI uses status moves. Move effect fields on `Move` (command `popular_efeitos_golpes`). (Confusion, Protect, Leech Seed, 2-turn moves and weight: done, see "Motor de golpes completo".)
- **UI:** home page at `/` (`core/views.py`, `templates/home.html`), Pokédex moved to `/pokedex/`; dark theme (later replaced, see "Novo visual").
- **Populate commands (user runs):** `popular_pokedex`, `popular_movimentos`, `popular_cries`, `popular_experiencia`, `popular_efeitos_golpes`, `popular_evolucoes`, `popular_peso`, `popular_gifs`.

**2026-12-02 · Evolution**
- Model `Evolucao` (origin → target, trigger, min level, item, raw conditions JSON), filled by `popular_evolucoes` (PokeAPI evolution chains). Rules in `pokedex/evolution.py`.
- Level-up evolutions happen at the official level. Item/trade/friendship/other triggers have no system yet → they become level evolutions at level 30 (or previous stage + 10, never before a level sibling, e.g. Slowking = Slowbro's 37). Shedinja ignored. Tyrogue uses Atk vs Def. Several options at the same level (Eevee) → fixed choice per Pokémon (its id).
- Evolution keeps IVs/IV rarity, level, XP and nickname; stats recalculated from the new species; moves re-equipped from the new learnset; `evolucoes` counter +1; can chain several stages at once.
- Evolves automatically at battle end (`BattleParticipant.evolution` JSON); EVOLUIR button on the detail page for Pokémon already above the level; detail page lists next evolutions. Animated "evolution moment" (`templates/_evolution_moment.html`, `static/js/evolution.js`, `static/css/evolution.css`) after battle and after the button. Migrations `pokedex/0008`, `battles/0005`.

**2026-12-02 · Home dialog fix**
- Home dialog box text was cut off (CSS width in `ch` + `nowrap`). Now `static/js/home.js` types it letter by letter with hidden spans, text wraps normally (desktop and mobile), full text without JS / with reduced motion.

**2026-12-02 · Game loop phase 1 (coins + shop)**
- New app `shop`: `Item` (pokéballs/pokelures by rarity, price, catch bonus, lure uses) and `InventoryItem` (per player); rules in `shop/economy.py`. `PerfilJogador.moedas` shown in the header. Shop page `/loja/` (`static/css/shop.css`).
- Instant gacha costs 100 coins (no coins = no cooldown started). Winning a wild battle gives coins (`BattleParticipant.coins_gained`, shown on the battle screen).
- Migrations `jogadores/0002`, `shop/0001-0002` (12 items + 200 coins/10 common balls to existing players; new players get it via signal), `battles/0006`. Item effects not used yet (phases 3 and 5).

**2026-12-02 · Game loop phase 2 (starter)**
- New players start with no Pokémon and must pick a starter at `/inicial/` (27 classic starters, Kanto→Paldea), once. It arrives at level 5 with every IV 21–31. Rules in `pokedex/starter.py`.
- `PerfilJogador.inicial_escolhido`; until it's true, `pokedex/middleware.py` redirects gameplay pages (capture, team, battle, shop) to the choice; home and Pokédex stay open. Signup goes straight to the choice. Migration `jogadores/0003` marks players who already had Pokémon. Page: `choose_starter.html`, `static/css/starter.css`, `static/js/starter.js`.

**2026-12-02 · Game loop phase 3 (wild capture)**
- Wild Pokémon now get random IVs (`sortear_ivs`) instead of fixed 15; the battle card shows species rarity and IV rarity.
- New battle action: throw a pokéball from the inventory (consumes 1). Chance = (capture_rate/255) × ball bonus × (1 − 2/3 × HP fraction), min 1%; mythic ball always catches (`battles/capture.py`, `services.throw_ball`, `/batalha/<id>/pokebola/`). Escape = lose the turn (only the wild attacks), can retry. Catch = new `PokemonCapturado` with the wild's species/level/IVs, battle status `captured` (`Battle.caught_pokemon`), XP like a win but no coins; ball-shake animation + cry. Migration `battles/0007`. `capture_rate` was already imported by `popular_pokedex`.

**2026-12-02 · Game loop phase 4 (team + Pokémon Center)**
- Team of up to 6 (`PokemonCapturado.posicao_equipe` = entry order), rules in `pokedex/team.py`; page `/equipe/` (reorder ▲▼, remove, add from the collection) + add/remove button on the detail page. Starter, pokéball catches and gacha join the team if there's room; migration `pokedex/0010` gives existing players a team (their 6 highest levels).
- BATALHAR now starts from the team (`/batalha/selvagem/`, first non-fainted leads). When the player's Pokémon faints, the next ready one enters automatically (`BattleParticipant.active`, action `switch`, swap animation in `battle-fx.js`); losing = whole team fainted. XP: winner standing gets win XP, fainted ones get loss XP; coins only for the one on the field at the win.
- Fainted (`desmaiado_ate`) = can't battle; free heal after 10 min or instant at `/centro-pokemon/` for 20 + 1 coin/level (single or "heal all"). Nav: Meus Pokémon / Equipe / Batalha / Centro. CSS `static/css/team.css`. Migrations `pokedex/0009-0010`, `battles/0008`.

**2026-12-02 · Game loop phase 5 (pokelures)**
- `shop.PlayerLure` (1 per player: active lure, uses left, cooldown) + rules in `shop/lures.py`. Activate from the shop (`/loja/pokelure/<id>/ativar/`, uses 1 from the bag); swap anytime (the old one returns to the bag only if unused). Each BATALHAR = 1 use; `Battle.lure` records it.
- Weighted roll: species rarity weight = species count × `SPECIES_BOOST`^tier (1.1…2.0 by lure); IVs = best of `IV_ROLLS` sets (2/3/4/6/8/12). No lure = same as before. Mythic lure ≈ 40% legendary/mythic species (vs 9%).
- Whole team faints with a lure active → lure lost + 10 min cooldown (log message). UI: lure chip with uses in the header (`shop/context_processors.py`), status panel + ATIVAR/TROCAR on the shop, line on the team page, tag on the battle screen. Migrations `shop/0003`, `battles/0009`. Tests `shop/test_lures.py`.

**2026-12-02 · Game loop phase 6 (auto battle)**
- `battles/auto.py`: auto battle plays the real wild battle turn by turn through `choose_move`/`throw_ball` (AI = `choose_best_move`), so types/moves, team order, faint/switch, XP, coins, evolution and lure all apply. Page `/batalha/auto/` (rules + start, up to 20 encounters per run), summary `/batalha/auto/<id>/` (`AutoBattleRun`), AUTO button on the battle screen (finishes the current battle).
- Rules per wild rarity (`AutoBattleSettings`, species and/or IV): **stop** = leave that battle open for manual play (default: legendary/mythic species); **capture** = ball type per rarity. It weakens the wild and throws when the ball is guaranteed, wild HP ≤ 50% or the next hit could KO; out of that ball → best weaker ball owned (never a pricier one); none → fights to win. Stop beats capture. Stops throwing if the last ready Pokémon is at ≤ 50% HP (avoids losing the lure).
- AUTO-SELECIONAR EQUIPE (`pokedex/team.py` `auto_select_team`, `/equipe/auto-selecionar/`): 6 non-fainted Pokémon with the highest stat sum at their level, strongest first. CSS `static/css/auto-battle.css`. Migration `battles/0010`. Tests `battles/test_auto.py` + `pokedex/test_team.py` (243 total).

**2026-12-02 · Novo visual (Retrô GBA) + modo escuro**
- Visual padrão "Retrô GBA refinado": tokens novos em `styles.css` + `static/css/theme-retro.css` (cabeçalho verde-azulado com faixa dourada, molduras duplas arredondadas, arena com céu e grama, HP em duas cores). Fontes Pixelify Sans/Atkinson Hyperlegible com `size-adjust` (os font-size antigos continuam valendo); Press Start 2P só no logo. Bordas usam `--line`, texto amarelo virou `--gold-text`.
- Modo escuro limpo (grafite, linhas finas, sem sombra dura) em `theme-dark.css`, ativo só com `data-theme="dark"`; botão lua/sol no cabeçalho (`static/js/theme.js`), escolha salva no localStorage e aplicada no `<head>` antes de renderizar.
- Cache: `base.html` põe `?v={{ asset_v }}` em todo CSS/JS e uma meta `asset-version`; a navegação parcial do `site.js` recarrega a página inteira quando a versão muda. Ao mudar CSS/JS, troque o valor de `asset_v` no `base.html` (e o `?v=` do `home.js` em `home.html`).

**2026-12-02 · Avisos no código**
- Comentários "⚠" (só comentários) onde há armadilhas: cache `asset_v` (base.html, home.html, site.js, topo de todo CSS/JS, settings), navegação parcial do site.js, valores ligados a este .md, preços/usos que vivem no banco (shop/0002), ordem de `RARIDADE_CHOICES`, `IV_KEYS` repetido, middleware do inicial, cooldown em cache, e cabeçalho com o comando em cada `popular_*`.

**2026-12-02 · Motor de golpes completo (regras da geração 9)**
- Novos: `battles/move_data.py` (tabelas por golpe), `field.py` (clima, terreno, Trick Room/Gravity..., telas e armadilhas por lado → `Battle.field`), `volatile.py` (confusão, Leech Seed, prender, Substitute, golpe carregando/recarga/fúria, Disable/Taunt/Encore... → `BattleParticipant.volatile`; fim de turno na ordem oficial), `effects.py`, `status_moves.py` (handler por golpe de status). `damage.py`, `variable_power.py`, `battle.py` reescritos; `services.py`, `views.py`, `auto.py` integrados.
- Confusão, Protect (1/3ⁿ seguido, falha se agir por último), Leech Seed, 2 turnos (Solar Beam, Fly/Dig/Dive...), recarga (Hyper Beam), Outrage/Rollout/Uproar/Bide, Toxic n/16, peso (Low Kick, Heavy Slam...), OHKO, Hidden Power, Metronome/Copycat/Sleep Talk, crítico por estágio, etc. Golpe obrigatório: tela mostra CONTINUAR e bloqueia pokébola; Mean Look/Wrap bloqueiam FUGIR; golpes bloqueados ficam desativados com o motivo. Roar/Whirlwind/Dragon Tail/Teleport encerram a batalha (status `ended`, sem XP).
- Sem sistema de habilidade, item segurado, gênero ou troca voluntária: golpes que dependem disso falham (listas em `move_data.py`); U-turn e cia. só dão dano; Return/Frustration = 70.
- `EspeciePokemon.peso` (hectogramas) + comando `popular_peso` (o usuário roda; sem peso, golpes de peso usam poder 60). Migrações `pokedex/0011`, `battles/0011`. CSS: chips novos em `battle.css`/`theme-retro.css`, `asset_v` = `2026-12-02-motor-golpes`. Testes `battles/test_moves.py` (282 no total).

**2026-12-03 · PvP 1v1**
- Decisões do usuário: desafio pelo nome de usuário (aceitar/recusar, expira em 10 min); desmaio no PvP não conta (ninguém vai ao Centro, mas só entra quem não está desmaiado); aposta opcional (os dois pagam no aceite, vencedor leva 2x, empate devolve); troca voluntária; nível real. Turno de 90 s com W.O. para quem já jogou; DESISTIR; uma batalha ativa por jogador.
- `battles/pvp.py` (regras, tudo validado no servidor com `select_for_update`), `pvp_views.py`, `PvpChallenge`, campos novos em `Battle` (wager, turn_deadline, pending_switch, end_reason), `BattleParticipant` (entered, has_chosen, chosen_switch) e `BattleAction.switched_out`. Migração `battles/0012`. A equipe pronta entra inteira no começo (congelada).
- Motor: `run_turn` aceita troca no meio do turno (`field.pvp` + `field.switch_in`): Roar/Whirlwind/Dragon Tail/Circle Throw arrastam um reserva aleatório; U-turn/Volt Switch/Flip Turn/Parting Shot/Teleport/Chilly Reception trocam pelo próximo pronto; Baton Pass (estágios + efeitos) e Shed Tail (substituto) funcionam no PvP. Selvagem sem mudança.
- Tela: a mesma `battle_detail` vista do lado de quem joga; faixa de vez/prazo, reservas para TROCAR/escolher quem entra, pokébolas do oponente. `/pvp/` (lobby) e link PvP com selo de desafios (`battles/context_processors.py`). Sem WebSocket: `static/js/pvp.js` consulta `/batalha/<id>/estado/` e `/pvp/estado/` a cada 3 s. `static/css/pvp.css`, `asset_v` = `2026-12-03-pvp`. AUTO/FUGIR/pokébola recusados no PvP. Testes `battles/test_pvp.py` (295 no total).

**2026-12-03 · Segurança (auditoria anti-trapaça)**
- `core/settings.py` reescrito: tudo pelo `.env` (`.env.example` novo): `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, HTTPS/HSTS/cookies seguros quando `DEBUG=False`, `BEHIND_PROXY`, `ADMIN_URL`, `DB_SSLMODE`, `CACHE_BACKEND=db`, `STATIC_ROOT=staticfiles/`, logs no console, CSP com nonce (`<script>` inline precisa de `nonce="{{ csp_nonce }}"`). `check --deploy` sem erros (só os avisos opcionais de HSTS subdomínio/preload).
- `core/security.py`: `parse_int` (formulário adulterado não dá 500), `rate_limit` (429 em `templates/429.html`): login 10/5 min por IP, cadastro 5 contas/dia por IP (anti-farm de kit inicial), desafio PvP 10/min, auto-batalha 6/min.
- Corridas de clique duplo: batalha selvagem trava o perfil (não abre duas), fuga trava a batalha, gacha paga+captura em transação, cura no Centro não cobra duas vezes, evoluir trava o pokémon. Limpeza de capturas não apaga quem está numa batalha ativa e reorganiza a equipe.
- Testes `jogadores/test_security.py` (308 no total).

**2026-12-04 · Navbar nova + microanimações**
- Logo SVG (pokébola com raio + "POKÉMON / BATTLE") no `base.html`; menu "Jogar" (Meus Pokémon, Equipe e batalha, Auto-batalha, PvP, + "Continuar batalha" se houver uma ativa) aberto por `static/js/nav.js`; link ativo marcado por `request.resolver_match.url_name`.
- Equipe e Batalha unificadas: `/equipe/` virou "Equipe e batalha" (painel com selvagem/auto/PvP + faixa de batalha em andamento); `/batalha/` só redireciona (sem aviso). Context processor novo `battles.context_processors.active_battle`.
- `static/css/motion.css` (último CSS): hover, entrada de página, menu, cabeçalho fixo em tela larga; tudo dentro de `prefers-reduced-motion: no-preference`; batalha e evolução ficam sem animação de entrada. `asset_v` = `2026-12-04-navbar-ui`. 309 testes.

**2026-12-04 · GIFs animados dos Pokémon**
- `EspeciePokemon.gif_frente_url` / `gif_costas_url` (Showdown, via PokeAPI) + comando `popular_gifs` (o usuário roda). Migração `pokedex/0012`. Templates/JS usam as properties `sprite` (GIF ou PNG) e `sprite_costas` (lado do jogador na batalha; cai no de frente espelhado). Sem GIF = PNG de sempre.
- CSS no fim do `motion.css`: GIF em `scale-down` (tamanhos variados) e em 2x via `zoom` na batalha/detalhe/captura/cards; GIF de costas não é espelhado. `asset_v` = `2026-12-04-gifs-animados`. 315 testes (`pokedex/test_sprites.py`).

**2026-12-04 · Pokémon centralizados nas elipses da batalha**
- As elipses saíram do fundo da `.battle-arena` (battle/theme-retro/theme-dark) e viraram `.battle-sprite::before`, com o centro na base da imagem (`object-position: 50% 100%`); cores por tema em `--platform-fill`/`--platform-ring`. PNG desce 10% (margem do sprite). `asset_v` = `2026-12-04-elipses-batalha`. 315 testes OK.

**2026-12-04 · Cutscene de 10 s na auto-batalha**
- Depois do POST da rodada (resumo) e do botão AUTO (tela de batalha), toca uma cutscene genérica de 10 s por encontro (`static/js/auto-cutscene.js` + `static/css/auto-cutscene.css`, include `battles/_auto_cutscene.html`): barra "Batalhando...", palco alternando silhuetas no campo / pokébola com cores de tipos / mini mapa com "!", caixa de texto GBA com frases e sons; resultado (Vitória/Derrota/Captura/Fugiu) no fim. Sem pular; página `inert` enquanto toca.
- Só visual: o resultado já está salvo; a view marca a sessão (`_queue_auto_cutscene`) e o primeiro GET consome (`_pop_auto_cutscene`), então recarregar não repete. `battle-fx.js` espera `AutoCutscene.finished()`. Menos movimento = 10 s parados. `asset_v` = `2026-12-04-auto-cutscene`. 318 testes.

**2026-12-04 · Cartas colecionáveis + ficha com abas + fonte Tiny5**
- Escolha do usuário (prévias em https://claude.ai/artifact/3M84CzSce8zs8DcvMF8L1D): cards "2" (carta colecionável), ficha "B" (hero + abas) e fonte "F2".
- Fonte pixel trocada de Pixelify Sans para Tiny5 (`theme-retro.css`, mesmo nome 'PW Pixel', size-adjust 150%): o 5 parecia 8/S e o C parecia O.
- Pokédex e Meus Pokémon: `.tcg-card` (moldura/brilho pela raridade, holográfico em épico+, inclinação 3D no mouse, HP/ATQ/DEF/VEL, estrelas de IV, desmaiado em cinza). Números em `_dados_da_carta` (views) e `EspeciePokemon.total_base`.
- Ficha: sprite grande na cor do tipo + abas Atributos / Golpes (golpes equipados) / Evolução (formas anteriores via `_formas_anteriores` + próximas). Tipos com cor oficial e nome em português (`pokedex/templatetags/pokemon_ui.py`, include `_type_chip.html`, também na batalha). Corrigido o "Mítico" invisível no escuro.
- CSS `static/css/poke-cards.css` (depois do theme-dark), JS `static/js/poke-cards.js` (delegação). Inclinação suavizada (máx. 4°, perspectiva por carta, caixa medida sem inclinação: na Pokédex a perspectiva da grade gigante distorcia as cartas). `asset_v` = `2026-12-04-cartas-tilt-suave`. 325 testes (`pokedex/test_cards.py`).

**2026-12-04 · Cena em pixel art no Centro**
- `/centro-pokemon/` ganhou uma cena grande em pixel art original (sala, balcão, máquina de cura, médica de cabelo índigo): SVG gerado de mapas de texto em `pokedex/templatetags/heal_center_art.py` (include `pokedex/_heal_center_scene.html`), cores em `static/css/heal-center.css` (paleta de noite no escuro; celular 4:3/1:1 com corte).
- Ao curar: `heal_view` grava `heal_scene` na sessão e o 1º GET consome; `static/js/heal-center.js` põe as pokébolas uma a uma, pisca com jingle próprio e a médica se despede. Só visual; 2º clique barrado no JS (id do pokémon agora em input hidden) e no servidor como antes. Menos movimento = sem piscar. `asset_v` = `2026-12-04-centro-cena`. 329 testes.

**2026-12-04 · Navbar de vidro que recolhe**
- Cabeçalho fixo em todas as telas, semitransparente com blur (`--night` a 88% no claro / 82% no escuro). Rolando além da altura dele, fica só a logo numa pílula; mouse sobre a logo, Tab do teclado ou 1º toque na logo (celular) reabre. Classes `nav-collapsed`/`nav-peek` no `<html>` (`static/js/nav.js`, CSS no `motion.css`). `asset_v` = `2026-12-04-navbar-vidro`. 329 testes.
- Extras (pedido "todos"): hambúrguer + gaveta no celular (cabeçalho 178 → 68 px; Jogar vira sanfona); menu de perfil (avatar com inicial: Olá, Tema, Som, Sair; reusa `[data-nav-menu]`, ids `#theme-toggle`/`#sound-toggle` mantidos e site.js/theme.js trocam só `[data-sound-icon]`/`[data-sound-state]`/`[data-theme-label]`); moedas animadas entre páginas (último saldo no sessionStorage, "+N/-N"); link "Pular para o conteúdo" (`main#conteudo`); barra de progresso de leitura (`--nav-progress` no `<html>`). `asset_v` = `2026-12-04-navbar-extras2`. 329 testes.
