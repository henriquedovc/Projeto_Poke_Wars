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
Official base-damage formula × modifier (STAB × type effectiveness × random 0.85–1.0 × crit 1.5 at 1/24). Status moves have no effect implemented yet.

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

1. **`battles/combatant,py`** has a comma instead of a dot; rename to `combatant.py` or imports fail.
2. **Local DB out of sync with code:** `createsuperuser` on the user's PC (local Postgres) failed with NOT NULL column **`boosts_captura`** in `jogadores_perfiljogador`. That column **does not exist** in the zip (`PerfilJogador` has only `usuario`, `data_criacao`). The local DB likely came from another version (probably a reverted "boosts" attempt via VSCode chat, same pattern as `evolucoes`). **Unresolved.** Options: recreate the DB and run `migrate` + both `popular_*` commands, or reconcile/drop the orphan column. Explain options, let the user choose.
3. No `requirements.txt`, `README.md` or `.env.example`.
4. `ALLOWED_HOSTS = []`; no `STATIC_ROOT` (needed for `collectstatic`; consider WhiteNoise).
5. Cooldown uses Django's cache — default local-memory cache isn't shared across processes in production; consider DB cache/Redis.
6. No automated tests; `battles` models/views/admin/tests are empty.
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

### 7.2 Battle engine (`battles/`)
Review/test `stats.py`, `damage.py`, `combatant.py`; continue step **6.3 damage engine**; then turn order (speed + move priority), battle loop, wild AI, auto simulation, status moves; finally 1v1/2v2 player battles (turn-based over HTTP).

### 7.3 Leveling/evolution (**paused on purpose**)
Stats should grow per level and on evolution, but this depends on XP/levels, which depend on battles. Resume after battle/XP exists. `evolucoes` counter already exists.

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
