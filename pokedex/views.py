from math import ceil
import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import ExpressionWrapper, F, IntegerField, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from battles.experience import progress as xp_progress
from core.security import parse_int
from battles.stats import calculate_hp, calculate_stat
from jogadores.models import PerfilJogador
from shop.economy import GACHA_COST, ShopError, spend_coins
from .gacha import FAIXAS_RARIDADE_IV, calcular_raridade_de_iv, calcular_raridade_geral
from .models import EspeciePokemon, Evolucao, PokemonCapturado
from .services import capturar_pokemon
from .evolution import evoluir, evolucoes_possiveis, proxima_evolucao
from .starter import (STARTER_IV_RANGE, STARTER_LEVEL, StarterError, choose_starter,
                      starter_regions)
from .team import (FREE_HEAL_MINUTES, HEAL_BASE_COST, HEAL_COST_PER_LEVEL, TEAM_SIZE, TeamError,
                   add_to_team, auto_select_team, fainted, heal_cost, heal_now, move_in_team,
                   remove_from_team, renumber_team, team)


# ⚠ O cooldown fica no cache do Django. O cache padrão (memória local) não é compartilhado entre
#   processos: em produção com vários workers, use cache em banco ou Redis (PROJECT_CONTEXT seção 6).
# ⚠ Valor (8 s) documentado no PROJECT_CONTEXT_POKE_WARS.md (4.2 e 7.1): se mudar, atualize o .md.
CAPTURE_COOLDOWN_SECONDS = 8
TEAM_CANDIDATES = 24   # pokémon fora da equipe mostrados na página da equipe (os de maior nível)


def _iv_total_expression():
	return ExpressionWrapper(
		F('iv_hp') + F('iv_ataque') + F('iv_defesa')
		+ F('iv_ataque_especial') + F('iv_defesa_especial') + F('iv_velocidade'),
		output_field=IntegerField(),
	)


def _capture_cleanup_preview(user, params):
	rarity_values = dict(EspeciePokemon.RARIDADE_CHOICES)
	selected_rarities = [value for value in params.getlist('raridade_especie') if value in rarity_values]
	iv_below = params.get('iv_geral_abaixo', '')
	iv_limits = {raridade: limite for limite, raridade in FAIXAS_RARIDADE_IV}
	if iv_below not in iv_limits:
		iv_below = ''
	mode = params.get('modo_filtro', 'qualquer')
	if mode not in ('qualquer', 'todos'):
		mode = 'qualquer'

	# ⚠ Pokémon numa batalha em andamento (selvagem ou PvP) nunca entra na limpeza: apagar o
	#   pokémon no meio da luta quebraria a batalha (e no PvP mudaria a equipe congelada).
	base = (PokemonCapturado.objects.filter(jogador__usuario=user)
	        .exclude(pk__in=pokemon_in_active_battles())
	        .select_related('especie'))
	conditions = []
	if selected_rarities:
		conditions.append(Q(especie__raridade__in=selected_rarities))
	if iv_below:
		minimum_total = ceil(iv_limits[iv_below] * 6 * 31)
		conditions.append(Q(iv_total__lt=minimum_total))

	if not conditions:
		matches = base.none()
	else:
		matches = base.annotate(iv_total=_iv_total_expression())
		condition = conditions[0]
		for next_condition in conditions[1:]:
			condition = condition & next_condition if mode == 'todos' else condition | next_condition
		matches = matches.filter(condition)

	return matches, {
		'raridades': EspeciePokemon.RARIDADE_CHOICES,
		'raridades_selecionadas': selected_rarities,
		'iv_geral_abaixo': iv_below,
		'modo_filtro': mode,
		'quantidade_para_deletar': matches.count() if conditions else 0,
		'filtro_configurado': bool(conditions),
	}


def pokemon_in_active_battles():
	"""Subconsulta com os ids de PokemonCapturado que estão numa batalha em andamento."""
	from battles.models import BattleParticipant
	# ⚠ O isnull=False é obrigatório: um NULL dentro de "NOT IN (...)" faz o SQL não devolver
	#   nada (selvagens não têm captured_pokemon), e aí a limpeza nunca acharia nenhum pokémon.
	return (BattleParticipant.objects
	        .filter(battle__status='active', captured_pokemon__isnull=False)
	        .values('captured_pokemon_id'))


def pokedex_list(request):
	base_pokemons = EspeciePokemon.objects.all()
	busca = request.GET.get('q', '').strip()
	tipo = request.GET.get('tipo', '').strip()
	raridade = request.GET.get('raridade', '').strip()
	pokemons = base_pokemons

	if busca:
		numero = parse_int(busca[1:] if busca.startswith('#') else busca)
		filtro_busca = Q(nome__icontains=busca)
		if numero is not None:
			filtro_busca |= Q(pokeapi_id=numero)
		pokemons = pokemons.filter(filtro_busca)
	if tipo:
		pokemons = pokemons.filter(Q(tipo_primario=tipo) | Q(tipo_secundario=tipo))
	if raridade in dict(EspeciePokemon.RARIDADE_CHOICES):
		pokemons = pokemons.filter(raridade=raridade)

	tipos = sorted({
		valor
		for primario, secundario in base_pokemons.values_list('tipo_primario', 'tipo_secundario')
		for valor in (primario, secundario)
		if valor
	})
	return render(request, 'pokedex/pokedex_list.html', {
		'pokemons': pokemons.order_by('pokeapi_id'),
		'total_pokemons': base_pokemons.count(),
		'tipos': tipos,
		'raridades': EspeciePokemon.RARIDADE_CHOICES,
		'filtros': {'q': busca, 'tipo': tipo, 'raridade': raridade},
	})


@login_required
def gacha_view(request):
	perfil, _ = PerfilJogador.objects.get_or_create(usuario=request.user)
	context = {'gacha_cost': GACHA_COST}
	if request.method == 'POST':
		especie = EspeciePokemon.objects.order_by('?').first()
		if especie is None:
			context['erro_captura'] = 'Ainda não há Pokémon disponíveis para captura.'
		elif perfil.moedas < GACHA_COST:
			context['erro_captura'] = (
				f'Moedas insuficientes: a captura custa {GACHA_COST} e você tem {perfil.moedas}. '
				'Vença batalhas para ganhar mais.'
			)
		else:
			cooldown_key = f'pokemon-capture-cooldown:{perfil.pk}'
			now = time.time()
			if not cache.add(cooldown_key, now, timeout=CAPTURE_COOLDOWN_SECONDS):
				last_capture = cache.get(cooldown_key)
				if last_capture is None and cache.add(cooldown_key, now, timeout=CAPTURE_COOLDOWN_SECONDS):
					last_capture = None
				else:
					remaining = max(1, ceil(CAPTURE_COOLDOWN_SECONDS - (now - (last_capture or now))))
					context['erro_captura'] = f'Aguarde {remaining} segundo(s) para iniciar outra captura.'
					context['capture_cooldown_seconds'] = remaining
			if 'erro_captura' not in context:
				try:
					# ⚠ Pagar e receber o pokémon juntos (atomic): se a criação falhar, as moedas voltam.
					with transaction.atomic():
						spend_coins(perfil, GACHA_COST)   # confere de novo no banco (dois cliques ao mesmo tempo)
						pokemon_capturado = capturar_pokemon(perfil, especie.id)
				except ShopError as error:
					cache.delete(cooldown_key)
					context['erro_captura'] = str(error)
			if 'erro_captura' not in context:
				context['pokemon_capturado'] = pokemon_capturado
				context['capture_cooldown_seconds'] = max(
					0,
					CAPTURE_COOLDOWN_SECONDS - (time.time() - now),
				)
				# Silhuetas da revelação. ⚠ A chave continua 'sprite_url' (o site.js lê
				#   candidate.sprite_url), mas o valor é especie.sprite: GIF se houver, senão o PNG.
				context['pokemon_revelacao'] = [
					{'nome': especie_candidata.nome, 'sprite_url': especie_candidata.sprite}
					for especie_candidata in EspeciePokemon.objects.filter(sprite_url__isnull=False)
					.exclude(sprite_url='')
					.exclude(pk=pokemon_capturado.especie_id)
					.order_by('?')
					.only('nome', 'sprite_url', 'gif_frente_url')[:12]
				]

	context['moedas'] = perfil.moedas
	context['sem_moedas'] = perfil.moedas < GACHA_COST
	_, context['limpeza'] = _capture_cleanup_preview(request.user, request.GET)

	return render(request, 'pokedex/gacha.html', context)


@login_required
def my_pokemons(request):
	base_capturas = PokemonCapturado.objects.filter(
		jogador__usuario=request.user
	).select_related('especie').order_by('-data_captura')
	busca = request.GET.get('q', '').strip()
	tipo = request.GET.get('tipo', '').strip()
	raridade = request.GET.get('raridade', '').strip()
	nivel_min = request.GET.get('nivel_min', '').strip()
	nivel_max = request.GET.get('nivel_max', '').strip()
	capturas = base_capturas

	if busca:
		filtro_busca = Q(especie__nome__icontains=busca) | Q(apelido__icontains=busca)
		capturas = capturas.filter(filtro_busca)
	if tipo:
		capturas = capturas.filter(Q(especie__tipo_primario=tipo) | Q(especie__tipo_secundario=tipo))
	if raridade in dict(EspeciePokemon.RARIDADE_CHOICES):
		capturas = capturas.filter(especie__raridade=raridade)
	if parse_int(nivel_min) is not None:
		capturas = capturas.filter(nivel__gte=parse_int(nivel_min))
	else:
		nivel_min = ''
	if parse_int(nivel_max) is not None:
		capturas = capturas.filter(nivel__lte=parse_int(nivel_max))
	else:
		nivel_max = ''

	tipos = sorted({
		valor
		for primario, secundario in base_capturas.values_list(
			'especie__tipo_primario', 'especie__tipo_secundario'
		).distinct()
		for valor in (primario, secundario)
		if valor
	})
	capturas = list(capturas)
	rotulos_raridade = dict(EspeciePokemon.RARIDADE_CHOICES)
	for captura in capturas:
		ivs = {
			'iv_hp': captura.iv_hp,
			'iv_ataque': captura.iv_ataque,
			'iv_defesa': captura.iv_defesa,
			'iv_ataque_especial': captura.iv_ataque_especial,
			'iv_defesa_especial': captura.iv_defesa_especial,
			'iv_velocidade': captura.iv_velocidade,
		}
		captura.media_ivs = f"{sum(ivs.values()) / len(ivs):.1f}".replace('.', ',')
		captura.raridade_iv_geral = calcular_raridade_geral(ivs)
		captura.raridade_iv_geral_label = rotulos_raridade[captura.raridade_iv_geral]
		captura.carta = _dados_da_carta(captura, ivs)
	_, limpeza = _capture_cleanup_preview(request.user, request.GET)
	return render(request, 'pokedex/my_pokemons.html', {
		'meus_pokemons': capturas,
		'total_capturas': base_capturas.count(),
		'tipos': tipos,
		'raridades': EspeciePokemon.RARIDADE_CHOICES,
		'filtros': {
			'q': busca,
			'tipo': tipo,
			'raridade': raridade,
			'nivel_min': nivel_min,
			'nivel_max': nivel_max,
		},
		'limpeza': limpeza,
	})


def _dados_da_carta(captura, ivs):
	"""
	Números da carta colecionável em Meus Pokémon (HP, ataque, defesa e velocidade no nível
	atual + estrelas do IV geral, de 1 a 5). Mesma conta da ficha (pokemon_detail).
	"""
	especie, nivel = captura.especie, captura.nivel
	media = sum(ivs.values()) / len(ivs)
	return {
		'hp': calculate_hp(especie.hp_base, captura.iv_hp, nivel),
		'ataque': calculate_stat(especie.ataque_base, captura.iv_ataque, nivel),
		'defesa': calculate_stat(especie.defesa_base, captura.iv_defesa, nivel),
		'velocidade': calculate_stat(especie.velocidade_base, captura.iv_velocidade, nivel),
		'estrelas': '★' * max(1, round(media / 31 * 5)),
	}


@login_required
@require_POST
def delete_filtered_captures(request):
	capturas, filtros = _capture_cleanup_preview(request.user, request.POST)
	return_to = request.POST.get('return_to', '')
	if not url_has_allowed_host_and_scheme(return_to, allowed_hosts={request.get_host()}):
		return_to = reverse('my_pokemons')

	if not filtros['filtro_configurado']:
		messages.error(request, 'Selecione ao menos um critério antes de deletar.')
	else:
		with transaction.atomic():
			# conta só os pokémon (o delete() também soma as linhas de golpes equipados)
			quantidade = capturas.count()
			capturas.delete()
			renumber_team(request.user.perfiljogador.pk)   # fecha os buracos na ordem da equipe
		messages.success(request, f'{quantidade} Pokémon(ns) deletado(s).')
	return redirect(return_to)


@login_required
def pokemon_detail(request, captura_id):
	captura = get_object_or_404(
		PokemonCapturado.objects.select_related('especie'),
		pk=captura_id,
		jogador__usuario=request.user,
	)
	atributos = [
		('HP', 'hp_base', 'iv_hp', True),
		('Ataque', 'ataque_base', 'iv_ataque', False),
		('Defesa', 'defesa_base', 'iv_defesa', False),
		('Ataque especial', 'ataque_especial_base', 'iv_ataque_especial', False),
		('Defesa especial', 'defesa_especial_base', 'iv_defesa_especial', False),
		('Velocidade', 'velocidade_base', 'iv_velocidade', False),
	]
	atributos_calculados = []
	ivs = {}
	for nome, campo_base, campo_iv, is_hp in atributos:
		base = getattr(captura.especie, campo_base)
		iv = getattr(captura, campo_iv)
		ivs[campo_iv] = iv
		raridade_iv = calcular_raridade_de_iv(iv)
		calcular = calculate_hp if is_hp else calculate_stat
		valor = calcular(base, iv, captura.nivel)
		maximo = calcular(255, 31, captura.nivel)
		atributos_calculados.append({
			'nome': nome,
			'base': base,
			'iv': iv,
			'raridade_iv': raridade_iv,
			'raridade_iv_label': dict(EspeciePokemon.RARIDADE_CHOICES)[raridade_iv],
			'valor': valor,
			'percentual': round(valor / maximo * 100) if maximo else 0,
		})
	media_ivs = f"{sum(ivs.values()) / len(ivs):.1f}".replace('.', ',')
	raridade_iv_geral = calcular_raridade_geral(ivs)

	evolucoes = evolucoes_possiveis(captura.especie)
	for opcao in evolucoes:
		opcao['faltam'] = max(0, opcao['nivel'] - captura.nivel)

	# Aba "Golpes": os golpes equipados (os mesmos que aparecem na batalha)
	golpes = list(captura.movimentos_atuais.order_by('nome'))
	rotulos_categoria = {'fisico': 'Físico', 'especial': 'Especial', 'status': 'Status'}
	for golpe in golpes:
		golpe.categoria_label = rotulos_categoria.get(golpe.categoria, golpe.categoria.title())

	return render(request, 'pokedex/pokemon_detail.html', {
		'captura': captura,
		'evolucoes': evolucoes,
		'formas_anteriores': _formas_anteriores(captura.especie),
		'golpes': golpes,
		'pode_evoluir': proxima_evolucao(captura) is not None,
		# Momento da evolução: aparece uma vez, logo depois de evoluir por aqui (ver evolve_pokemon)
		'evolution': request.session.pop(_chave_evolucao(captura), None),
		'evolution_key': f'detalhe-{captura.pk}-{captura.evolucoes}',
		'atributos': atributos_calculados,
		'nome_exibido': captura.apelido or captura.especie.nome,
		'xp': xp_progress(captura),
		'media_ivs': media_ivs,
		'raridade_iv_geral': raridade_iv_geral,
		'raridade_iv_geral_label': dict(EspeciePokemon.RARIDADE_CHOICES)[raridade_iv_geral],
	})


def _formas_anteriores(especie, limite=2):
	"""
	Formas anteriores da espécie na cadeia de evolução, da mais antiga para a mais nova
	(Charizard -> [Charmander, Charmeleon]). Usado na aba "Evolução" da ficha.
	Se houver mais de uma origem (raro), segue a de menor número da Pokédex.
	"""
	anteriores = []
	atual = especie
	for _ in range(limite):
		seta = (Evolucao.objects.filter(especie_destino=atual)
		        .select_related('especie_origem')
		        .order_by('especie_origem__pokeapi_id').first())
		if seta is None:
			break
		atual = seta.especie_origem
		anteriores.insert(0, atual)
	return anteriores


def _chave_evolucao(captura):
	return f'evolucao_pendente_{captura.pk}'


@login_required
@require_POST
def evolve_pokemon(request, captura_id):
	"""
	Botão EVOLUIR da ficha. Normalmente a evolução acontece sozinha no fim da batalha;
	o botão serve para pokemons que já tinham o nível antes do sistema de evolução
	(ou que tiveram o nível mudado no admin).
	"""
	from battles.models import Battle

	with transaction.atomic():
		# trava o pokémon: dois cliques ao mesmo tempo não evoluem duas vezes
		captura = get_object_or_404(PokemonCapturado.objects.select_for_update(),
		                            pk=captura_id, jogador__usuario=request.user)
		if Battle.objects.filter(status='active', participants__captured_pokemon=captura).exists():
			messages.error(request, 'Termine a batalha em andamento antes de evoluir.')
			passos = None
		else:
			passos = evoluir(captura)
			if not passos:
				messages.info(request, 'Este pokémon ainda não pode evoluir.')
	if passos:
		request.session[_chave_evolucao(captura)] = passos
	return redirect('pokemon_detail', captura_id=captura.pk)


@login_required
def choose_starter_view(request):
	"""Escolha única do pokémon inicial (pokedex/starter.py)."""
	perfil = request.user.perfiljogador
	if perfil.inicial_escolhido:
		if request.method == 'POST':
			messages.info(request, 'Você já escolheu seu pokémon inicial.')
		return redirect('my_pokemons')

	if request.method == 'POST':
		especie_id = parse_int(request.POST.get('especie'))
		especie = EspeciePokemon.objects.filter(pk=especie_id).first() if especie_id is not None else None
		if especie is None:
			messages.error(request, 'Escolha um dos pokémon antes de confirmar.')
			return redirect('choose_starter')
		try:
			pokemon = choose_starter(perfil, especie)
		except StarterError as error:
			messages.error(request, str(error))
			return redirect('choose_starter')
		messages.success(request, f'{especie.nome.title()} agora é seu parceiro! Que comece a jornada.')
		return redirect('pokemon_detail', captura_id=pokemon.pk)

	return render(request, 'pokedex/choose_starter.html', {
		'regions': starter_regions(),
		'starter_level': STARTER_LEVEL,
		'iv_min': STARTER_IV_RANGE[0],
		'iv_max': STARTER_IV_RANGE[1],
	})


# ---------- equipe e Centro Pokémon (fase 4, regras em pokedex/team.py) ----------

def _voltar(request, padrao='team'):
	"""Depois de um botão da equipe, volta para a página de onde veio (se for deste site)."""
	destino = request.POST.get('next', '')
	if url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
		return redirect(destino)
	return redirect(padrao)


@login_required
def team_view(request):
	perfil = request.user.perfiljogador
	equipe = list(team(perfil))
	fora = (PokemonCapturado.objects.filter(jogador=perfil, posicao_equipe__isnull=True)
	        .select_related('especie').order_by('-nivel', 'data_captura')[:TEAM_CANDIDATES])
	return render(request, 'pokedex/team.html', {
		'equipe': equipe,
		'vagas': range(TEAM_SIZE - len(equipe)),
		'team_size': TEAM_SIZE,
		'pode_batalhar': any(not p.desmaiado for p in equipe),
		'candidatos': fora,
		'total_fora': PokemonCapturado.objects.filter(jogador=perfil, posicao_equipe__isnull=True).count(),
		'free_heal_minutes': FREE_HEAL_MINUTES,
	})


@login_required
@require_POST
def team_change(request, captura_id, acao):
	"""Botões da equipe: adicionar, remover, subir (entra antes) e descer (entra depois)."""
	if acao not in ('adicionar', 'remover', 'subir', 'descer'):
		raise Http404
	captura = get_object_or_404(PokemonCapturado, pk=captura_id, jogador__usuario=request.user)
	nome = captura.apelido or captura.especie.nome
	try:
		if acao == 'adicionar':
			add_to_team(captura)
			messages.success(request, f'{nome} entrou na equipe (posição {captura.posicao_equipe}).')
		elif acao == 'remover':
			remove_from_team(captura)
			messages.info(request, f'{nome} saiu da equipe.')
		elif acao == 'subir':
			move_in_team(captura, -1)
		elif acao == 'descer':
			move_in_team(captura, +1)
	except TeamError as error:
		messages.error(request, str(error))
	return _voltar(request)


@login_required
@require_POST
def team_auto_select(request):
	"""Botão AUTO-SELECIONAR: a equipe vira os 6 não desmaiados com a maior soma de status."""
	try:
		equipe = auto_select_team(request.user.perfiljogador)
	except TeamError as error:
		messages.error(request, str(error))
	else:
		nomes = ', '.join(p.apelido or p.especie.nome for p in equipe)
		messages.success(request, f'Equipe montada pelos maiores status: {nomes}.')
	return _voltar(request)


@login_required
def pokemon_center(request):
	perfil = request.user.perfiljogador
	desmaiados = list(fainted(perfil))
	for pokemon in desmaiados:
		pokemon.custo_cura = heal_cost(pokemon)
	return render(request, 'pokedex/pokemon_center.html', {
		'desmaiados': desmaiados,
		'custo_total': sum(p.custo_cura for p in desmaiados),
		'moedas': perfil.moedas,
		'free_heal_minutes': FREE_HEAL_MINUTES,
		'heal_base_cost': HEAL_BASE_COST,
		'heal_cost_per_level': HEAL_COST_PER_LEVEL,
		'cura_animacao': request.session.pop(HEAL_SCENE_KEY, 0),   # só no 1º GET depois da cura
	})


# Animação da cura (static/js/heal-center.js): o POST guarda na sessão quantos pokémon curou
# e o GET seguinte do Centro consome (session.pop), então recarregar não toca de novo.
# ⚠ Só visual: a cura já foi feita e cobrada no heal_now() antes da animação.
HEAL_SCENE_KEY = 'heal_scene'


@login_required
@require_POST
def heal_view(request):
	"""Cura na hora, pagando moedas: um pokémon (campo 'pokemon') ou todos os desmaiados."""
	perfil = request.user.perfiljogador
	escolhido = parse_int(request.POST.get('pokemon'))
	if escolhido is not None:
		pokemons = [get_object_or_404(PokemonCapturado, pk=escolhido, jogador=perfil)]
	else:
		pokemons = list(fainted(perfil))
	try:
		custo = heal_now(perfil, pokemons)
	except TeamError as error:
		messages.error(request, str(error))
	else:
		quantos = len(pokemons)
		request.session[HEAL_SCENE_KEY] = quantos   # pede a animação (só quando a cura deu certo)
		messages.success(request, f'{quantos} pokémon curado(s) por {custo} moedas. Prontos para a batalha!')
	return redirect('pokemon_center')
