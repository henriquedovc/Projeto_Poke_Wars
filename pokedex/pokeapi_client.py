import requests

BASE_URL = "https://pokeapi.co/api/v2/"


def buscar_pokemon(identificador):
    """Busca dados de forma/stats/tipos de um Pokemon (endpoint /pokemon/)."""
    resposta = requests.get(f"{BASE_URL}pokemon/{identificador}")
    resposta.raise_for_status()
    return resposta.json()


def buscar_especie(identificador):
    """Busca dados da espécie: capture_rate, is_legendary, is_mythical (endpoint /pokemon-species/)."""
    resposta = requests.get(f"{BASE_URL}pokemon-species/{identificador}")
    resposta.raise_for_status()
    return resposta.json()


def extrair_stat(dados_pokemon, nome_stat):
    """Procura um stat específico (ex: 'hp', 'attack') dentro da lista de stats."""
    for entrada in dados_pokemon['stats']:
        if entrada['stat']['name'] == nome_stat:
            return entrada['base_stat']
    return 0

def buscar_movimento(identificador):
    """Busca dados de um golpe específico (endpoint /move/)."""
    resposta = requests.get(f"{BASE_URL}move/{identificador}")
    resposta.raise_for_status()
    return resposta.json()


def extrair_learnset_level_up(dados_pokemon):
    """
    Retorna uma lista de (nome_do_golpe, nivel) só dos golpes aprendidos
    por level-up, pegando o menor nível encontrado entre as versões do jogo.
    """
    learnset = {}

    for entrada in dados_pokemon['moves']:
        nome_golpe = entrada['move']['name']

        for detalhe in entrada['version_group_details']:
            if detalhe['move_learn_method']['name'] == 'level-up':
                nivel = detalhe['level_learned_at']
                if nivel > 0:
                    if nome_golpe not in learnset or nivel < learnset[nome_golpe]:
                        learnset[nome_golpe] = nivel

    return list(learnset.items())


def extrair_cry(dados_pokemon):
    """
    URL do áudio (cry) do pokemon, ou None.
    'latest' é o som dos jogos novos; 'legacy' é o som antigo (só existe até a 5ª geração).
    """
    cries = dados_pokemon.get('cries') or {}
    return cries.get('latest') or cries.get('legacy')


# ---------- evoluções ----------

def listar_cadeias_evolucao():
    """URLs de todas as cadeias de evolução (endpoint /evolution-chain/, sem paginação)."""
    resposta = requests.get(f"{BASE_URL}evolution-chain/?limit=10000")
    resposta.raise_for_status()
    return [item['url'] for item in resposta.json()['results']]


def buscar_cadeia_evolucao(url):
    """Busca uma cadeia de evolução completa (ex.: bulbasaur -> ivysaur -> venusaur)."""
    resposta = requests.get(url)
    resposta.raise_for_status()
    return resposta.json()


def id_da_url(url):
    """'https://pokeapi.co/api/v2/pokemon-species/133/' -> 133"""
    return int(url.rstrip('/').split('/')[-1])


# Ordem de preferência quando a mesma evolução tem mais de um jeito de acontecer
# (ex.: Magnezone evolui por local especial nos jogos antigos e por Thunder Stone nos novos:
# fica o item, que é mais fácil de virar uma regra no futuro do que um local do mapa).
_PRIORIDADE_GATILHO = {'use-item': 1, 'level-up': 2, 'trade': 3}


def _prioridade_detalhe(detalhe):
    gatilho = detalhe['trigger']['name']
    if gatilho == 'level-up' and detalhe.get('min_level'):
        return (0, detalhe['min_level'])   # evolução por nível "pura" ganha de todas
    if gatilho == 'shed':
        return (9, 0)                      # Shedinja: só se não tiver outro jeito
    return (_PRIORIDADE_GATILHO.get(gatilho, 5), 0)


def _simplificar(valor):
    """{'name': 'water-stone', 'url': ...} -> 'water-stone'; o resto fica como está."""
    if isinstance(valor, dict) and 'name' in valor:
        return valor['name']
    return valor


def extrair_evolucoes(cadeia):
    """
    Percorre a cadeia (que é uma árvore: Eevee tem 8 galhos) e devolve uma lista de dicts:
    {'origem': pokeapi_id, 'destino': pokeapi_id, 'gatilho': 'level-up', 'nivel_minimo': 16,
     'item': '', 'condicoes': {...}}
    Se a PokeAPI listar vários jeitos de evoluir, escolhe um (ver _prioridade_detalhe)
    e guarda os outros gatilhos em condicoes['outros_gatilhos'].
    """
    evolucoes = []
    pendentes = [cadeia['chain']]
    while pendentes:
        no = pendentes.pop()
        origem = id_da_url(no['species']['url'])
        for filho in no['evolves_to']:
            pendentes.append(filho)
            detalhes = filho.get('evolution_details') or []
            if not detalhes:
                continue
            escolhido = min(detalhes, key=_prioridade_detalhe)
            gatilho = escolhido['trigger']['name']
            condicoes = {
                chave: _simplificar(valor)
                for chave, valor in escolhido.items()
                if chave not in ('trigger', 'min_level', 'item') and valor not in (None, '', False)
            }
            outros = sorted({d['trigger']['name'] for d in detalhes if d is not escolhido} - {gatilho})
            if outros:
                condicoes['outros_gatilhos'] = outros
            evolucoes.append({
                'origem': origem,
                'destino': id_da_url(filho['species']['url']),
                'gatilho': gatilho if gatilho in ('level-up', 'use-item', 'trade', 'shed') else 'other',
                'nivel_minimo': escolhido.get('min_level') if gatilho == 'level-up' else None,
                'item': _simplificar(escolhido.get('item')) or '',
                'condicoes': condicoes,
            })
    return evolucoes
