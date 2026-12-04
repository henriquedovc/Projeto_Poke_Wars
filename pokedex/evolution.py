"""
Evolução dos pokemons capturados.

De onde vêm os dados: model Evolucao, preenchido pelo comando popular_evolucoes
(cadeias de evolução da PokeAPI).

Quando um pokemon evolui:
- Evolução por nível (Bulbasaur -> Ivysaur no nível 16): no nível oficial.
- Evolução que nos jogos depende de algo que o Poke Wars ainda NÃO tem
  (pedra/item, troca, amizade, horário, golpe conhecido, local...): vira
  evolução por nível também, num "nível alternativo" (ver nivel_para_evoluir).
  O gatilho original continua salvo no banco, então quando existirem itens
  (loja do roadmap) dá para trocar essa regra sem importar nada de novo.
- Shedinja (aparece "de brinde" quando Nincada evolui) é ignorado.

O que muda e o que fica:
- Muda a espécie. Os atributos são calculados na hora a partir da espécie,
  do nível e dos IVs (battles/stats.py), então ficam maiores automaticamente.
- Os golpes são reequipados com o learnset da espécie nova (golpes novos).
- Ficam iguais: IVs (e por isso a raridade de IV), nível, XP, apelido.
  A raridade da ESPÉCIE é da espécie, então ela é a da evolução.
"""
from battles.stats import calculate_stat

from .models import Evolucao
from .services import equipar_golpes_iniciais

# ⚠ Regras documentadas no PROJECT_CONTEXT_POKE_WARS.md (changelog "Evolution"): se mudar, atualize o .md.
#   As evoluções vêm do banco: sem rodar `python manage.py popular_evolucoes`, nada evolui.
# Nível usado nas evoluções que, nos jogos, não são por nível (pedra, troca, amizade...)
NIVEL_EVOLUCAO_ALTERNATIVA = 30
# Se a forma anterior evoluiu no nível X, a próxima evolução alternativa só vem em X + 10
# (ex.: Haunter vem no 25, então Gengar, que é por troca, fica no 35).
NIVEIS_DEPOIS_DA_ANTERIOR = 10
MAX_NIVEL = 100
GATILHOS_IGNORADOS = ('shed',)

GATILHO_DESCRICAO = {
    'use-item': 'item',
    'trade': 'troca',
    'other': 'condição especial',
}


def eh_evolucao_por_nivel(evolucao):
    return evolucao.gatilho == 'level-up' and bool(evolucao.nivel_minimo)


def nivel_para_evoluir(evolucao, _visitadas=None):
    """Nível em que essa evolução acontece no Poke Wars."""
    if eh_evolucao_por_nivel(evolucao):
        return evolucao.nivel_minimo

    _visitadas = (_visitadas or set()) | {evolucao.pk}
    nivel = NIVEL_EVOLUCAO_ALTERNATIVA

    # Precisa vir depois da evolução anterior (Pichu -> Pikachu -> Raichu)
    for anterior in Evolucao.objects.filter(especie_destino=evolucao.especie_origem).exclude(pk__in=_visitadas):
        nivel = max(nivel, nivel_para_evoluir(anterior, _visitadas) + NIVEIS_DEPOIS_DA_ANTERIOR)

    # Se a mesma espécie também tem uma evolução por nível, a alternativa não pode
    # "furar a fila" dela (Slowpoke: Slowbro no 37; Slowking, que é por troca, também no 37)
    niveis_irmas = [
        irma.nivel_minimo
        for irma in Evolucao.objects.filter(especie_origem=evolucao.especie_origem, gatilho='level-up',
                                            nivel_minimo__isnull=False)
    ]
    if niveis_irmas:
        nivel = max(nivel, min(niveis_irmas))
    return min(nivel, MAX_NIVEL)


def descrever_gatilho(evolucao):
    """Texto curto de como seria nos jogos oficiais, para mostrar na ficha."""
    if eh_evolucao_por_nivel(evolucao):
        return f"nível {evolucao.nivel_minimo}"
    if evolucao.gatilho == 'use-item' and evolucao.item:
        return f"item {evolucao.item.replace('-', ' ')}"
    if evolucao.gatilho == 'level-up':
        if 'min_happiness' in evolucao.condicoes or 'min_affection' in evolucao.condicoes:
            return 'amizade'
        if 'known_move' in evolucao.condicoes or 'known_move_type' in evolucao.condicoes:
            return 'golpe conhecido'
        if 'location' in evolucao.condicoes:
            return 'local especial'
        return 'condição especial'
    return GATILHO_DESCRICAO.get(evolucao.gatilho, evolucao.gatilho)


def _atende_atributos(evolucao, captura):
    """
    Tyrogue: vira Hitmonlee se Ataque > Defesa, Hitmonchan se Ataque < Defesa,
    Hitmontop se forem iguais (condição relative_physical_stats da PokeAPI).
    """
    relacao = evolucao.condicoes.get('relative_physical_stats')
    if relacao is None:
        return True
    especie = captura.especie
    ataque = calculate_stat(especie.ataque_base, captura.iv_ataque, captura.nivel)
    defesa = calculate_stat(especie.defesa_base, captura.iv_defesa, captura.nivel)
    comparacao = (ataque > defesa) - (ataque < defesa)   # 1, -1 ou 0
    return comparacao == relacao


def evolucoes_possiveis(especie):
    """Todas as evoluções da espécie (menos Shedinja), com o nível do Poke Wars."""
    evolucoes = (Evolucao.objects.filter(especie_origem=especie)
                 .exclude(gatilho__in=GATILHOS_IGNORADOS)
                 .select_related('especie_destino')
                 .order_by('especie_destino__pokeapi_id'))
    return [
        {
            'evolucao': evolucao,
            'especie': evolucao.especie_destino,
            'nivel': nivel_para_evoluir(evolucao),
            'gatilho_original': descrever_gatilho(evolucao),
            'alternativa': not eh_evolucao_por_nivel(evolucao),
        }
        for evolucao in evolucoes
    ]


def proxima_evolucao(captura):
    """
    A evolução que o pokemon pode fazer AGORA, ou None.
    Quando há mais de uma opção no mesmo nível (Eevee, Wurmple, Rockruff...),
    a escolha depende do próprio pokemon (o id dele): é sempre a mesma para ele,
    mas pokemons diferentes da mesma espécie podem evoluir para formas diferentes,
    parecido com a "personalidade" dos jogos.
    """
    candidatas = [
        opcao for opcao in evolucoes_possiveis(captura.especie)
        if opcao['nivel'] <= captura.nivel and _atende_atributos(opcao['evolucao'], captura)
    ]
    if not candidatas:
        return None
    primeiro_nivel = min(opcao['nivel'] for opcao in candidatas)
    candidatas = [opcao for opcao in candidatas if opcao['nivel'] == primeiro_nivel]
    return candidatas[(captura.pk or 0) % len(candidatas)]['evolucao']


def evoluir(captura):
    """
    Evolui o pokemon enquanto ele puder (um nv.40 Charmander criado pelo admin
    vira Charmeleon e depois Charizard). Devolve a lista de passos, cada um um
    dict pronto para a tela (e para salvar em JSON):
    {'de': {...}, 'para': {...}, 'golpes_novos': ['vine-whip', ...]}
    Lista vazia = não evoluiu.
    """
    passos = []
    for _ in range(3):   # nenhuma cadeia tem mais de 3 estágios; evita laço infinito com dados ruins
        evolucao = proxima_evolucao(captura)
        if evolucao is None:
            break
        golpes_antes = set(captura.movimentos_atuais.values_list('pk', flat=True))
        especie_antes = captura.especie

        captura.especie = evolucao.especie_destino
        captura.evolucoes += 1
        captura.save(update_fields=['especie', 'evolucoes'])
        equipar_golpes_iniciais(captura)

        golpes_novos = [golpe.nome for golpe in captura.movimentos_atuais.all() if golpe.pk not in golpes_antes]
        passos.append({
            'de': resumo_especie(especie_antes),
            'para': resumo_especie(captura.especie),
            'golpes_novos': golpes_novos,
        })
    return passos


def resumo_especie(especie):
    """O mínimo da espécie que a animação de evolução precisa (vai para JSON)."""
    return {
        'id': especie.pk,
        'nome': especie.nome,
        'sprite': especie.sprite,   # GIF animado se houver, senão o PNG
        'cry': especie.cry_url or '',
    }
