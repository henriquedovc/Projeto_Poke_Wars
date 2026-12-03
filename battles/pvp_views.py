"""
Telas do PvP (regras em battles/pvp.py; a batalha em si usa a mesma tela da selvagem,
battle_detail, que muda o que mostra quando battle.mode == 'pvp').

⚠ Segurança: toda view exige login; as de batalha usam views._get_my_battle (404 para quem não
está na batalha) e as de desafio filtram pelo jogador logado dentro do pvp.py. Tudo que muda
algo é POST (com CSRF). Os JSON de estado não contam nada que a tela do jogador não mostre.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core.security import rate_limit

from . import pvp
from .models import Battle, PvpChallenge
from .views import _get_my_battle, pvp_version


@login_required
def pvp_lobby(request):
    """Página do PvP: desafiar alguém, desafios recebidos/enviados e últimos duelos."""
    perfil = request.user.perfiljogador
    pvp.expire_old_challenges()
    received = (PvpChallenge.objects.filter(opponent=perfil, status='pending')
                .select_related('challenger__usuario'))
    sent = (PvpChallenge.objects.filter(challenger=perfil, status='pending')
            .select_related('opponent__usuario'))
    history = []
    for battle in (Battle.objects.filter(mode='pvp', participants__player=perfil)
                   .exclude(status='active').distinct().order_by('-updated_at')[:10]):
        my_side = pvp.side_of(battle, perfil)
        foe = pvp.opponent_player(battle, perfil)
        history.append({
            'battle': battle,
            'opponent': foe.usuario.username if foe else '?',
            'result': 'Empate' if battle.winner_side is None
            else ('Vitória' if battle.winner_side == my_side else 'Derrota'),
        })
    return render(request, 'battles/pvp_lobby.html', {
        'received': received,
        'sent': sent,
        'history': history,
        'active_battle': pvp.active_battle(perfil),
        'ready_count': len(pvp.ready_team(perfil)),
        'max_wager': pvp.MAX_WAGER,
        'turn_seconds': pvp.TURN_SECONDS,
        'challenge_minutes': pvp.CHALLENGE_MINUTES,
        'lobby_version': _lobby_version(perfil),
    })


def _lobby_version(perfil):
    """Muda quando chega/sai um desafio ou começa uma batalha: o pvp.js recarrega o lobby."""
    pending = (PvpChallenge.objects.filter(Q(opponent=perfil) | Q(challenger=perfil), status='pending')
               .order_by('pk').values_list('pk', flat=True))
    battle = pvp.active_battle(perfil)
    return f"{'-'.join(map(str, pending))}|{battle.pk if battle else ''}"


@login_required
@require_GET
def pvp_lobby_state(request):
    perfil = request.user.perfiljogador
    pvp.expire_old_challenges()
    battle = pvp.active_battle(perfil)
    return JsonResponse({
        'version': _lobby_version(perfil),
        'battle_url': f'/batalha/{battle.pk}/' if battle and battle.mode == 'pvp' else '',
    })


@login_required
@require_POST
@rate_limit('pvp-challenge', 10, 60)   # evita encher a caixa de desafios de alguém (spam)
def pvp_challenge(request):
    try:
        challenge = pvp.create_challenge(request.user.perfiljogador, request.POST.get('username'),
                                         request.POST.get('wager'))
        messages.success(request, f"Desafio enviado para {challenge.opponent.usuario.username}. "
                                  "Assim que aceitar, a batalha começa.")
    except pvp.PvpError as error:
        messages.error(request, str(error))
    return redirect('pvp_lobby')


@login_required
@require_POST
def pvp_answer(request, challenge_id, answer):
    """Aceitar, recusar (desafiado) ou cancelar (desafiante) um desafio."""
    perfil = request.user.perfiljogador
    try:
        if answer == 'aceitar':
            battle = pvp.accept_challenge(challenge_id, perfil)
            return redirect('battle_detail', battle_id=battle.pk)
        if answer == 'recusar':
            pvp.decline_challenge(challenge_id, perfil)
            messages.info(request, 'Desafio recusado.')
        elif answer == 'cancelar':
            pvp.cancel_challenge(challenge_id, perfil)
            messages.info(request, 'Desafio cancelado.')
    except pvp.PvpError as error:
        messages.error(request, str(error))
    return redirect('pvp_lobby')


@login_required
@require_POST
def pvp_replace(request, battle_id):
    """O pokemon desmaiou: escolhe quem entra."""
    battle = _get_my_battle(request, battle_id)
    try:
        pvp.choose_replacement(battle, request.user.perfiljogador, request.POST.get('switch'))
    except pvp.PvpError as error:
        messages.error(request, str(error))
    return redirect('battle_detail', battle_id=battle.pk)


@login_required
@require_POST
def pvp_forfeit(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    try:
        pvp.forfeit(battle, request.user.perfiljogador)
        messages.info(request, 'Você desistiu do duelo.')
    except pvp.PvpError as error:
        messages.error(request, str(error))
    return redirect('battle_detail', battle_id=battle.pk)


@login_required
@require_POST
def pvp_timeout(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    try:
        pvp.claim_timeout(battle, request.user.perfiljogador)
        messages.success(request, 'O tempo do oponente acabou: vitória por W.O.!')
    except pvp.PvpError as error:
        messages.error(request, str(error))
    return redirect('battle_detail', battle_id=battle.pk)


@login_required
@require_GET
def pvp_state(request, battle_id):
    """Estado curto da batalha para o pvp.js saber quando recarregar a tela (a cada poucos segundos)."""
    battle = _get_my_battle(request, battle_id)
    seconds = 0
    if battle.turn_deadline and battle.status == 'active':
        seconds = max(0, int((battle.turn_deadline - timezone.now()).total_seconds()))
    return JsonResponse({
        'version': pvp_version(battle),
        'status': battle.status,
        'deadline_seconds': seconds,
    })
