"""
Ajudantes de segurança usados pelas views.

    parse_int(...)      -> lê um número de um campo de formulário sem nunca dar erro 500
    client_ip(request)  -> IP de quem fez o pedido (atrás de proxy, ver RATELIMIT_IP_HEADER)
    rate_limit(...)     -> decorator: limita quantos pedidos um jogador/IP faz num intervalo

⚠ O limite usa o cache do Django. O cache padrão (memória local, LocMemCache) é separado em
  cada processo: em produção com vários workers, use CACHE_BACKEND=db no .env (e rode
  `python manage.py createcachetable` uma vez), senão cada worker conta sozinho.
"""
import logging
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render

# Maior valor de um IntegerField/AutoField no PostgreSQL. Número maior que isso no filtro
# do banco dá DataError (erro 500), então parse_int recusa antes.
MAX_DB_INT = 2_147_483_647

logger = logging.getLogger('pokewars.security')


def parse_int(value, default=None, min_value=0, max_value=MAX_DB_INT):
    """
    Converte o texto de um formulário em int. Devolve `default` se não for um número inteiro
    ou se estiver fora de [min_value, max_value].
    ⚠ Não use str.isdigit() para isso: '²' passa no isdigit() mas quebra o int() (erro 500),
      e um número gigante quebra a consulta no banco.
    """
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if (min_value is not None and number < min_value) or (max_value is not None and number > max_value):
        return default
    return number


def client_ip(request):
    """
    IP de quem fez o pedido.
    Atrás de um proxy (Render, Railway, nginx...), REMOTE_ADDR é o IP do proxy: configure
    RATELIMIT_IP_HEADER=HTTP_X_FORWARDED_FOR no .env. Usamos o ÚLTIMO IP da lista, que é o que
    o seu proxy acrescentou (os primeiros podem ser inventados pelo próprio jogador).
    """
    header = getattr(settings, 'RATELIMIT_IP_HEADER', '')
    if header:
        forwarded = request.META.get(header, '')
        ips = [ip.strip() for ip in forwarded.split(',') if ip.strip()]
        if ips:
            return ips[-1]
    return request.META.get('REMOTE_ADDR', '') or 'desconhecido'


def hit_limit(key, limit, window_seconds):
    """
    Conta mais um pedido na chave. Devolve True se passou do limite neste intervalo.
    A janela começa no primeiro pedido e dura window_seconds (janela fixa, simples e barata).
    """
    cache_key = f'ratelimit:{key}'
    if cache.add(cache_key, 1, timeout=window_seconds):
        return limit < 1
    try:
        count = cache.incr(cache_key)
    except ValueError:   # a chave expirou entre o add e o incr: começa uma janela nova
        cache.add(cache_key, 1, timeout=window_seconds)
        count = 1
    return count > limit


def rate_limit(scope, limit, window_seconds, by='user', methods=('POST',)):
    """
    Decorator de view: depois de `limit` pedidos em `window_seconds`, responde 429
    (página "Calma aí, treinador!") até a janela acabar.
        scope -> nome do limite (cada view tem o seu contador)
        by    -> 'user' (jogador logado; sem login usa o IP) ou 'ip'
        methods -> só esses métodos contam (por padrão só POST: abrir a página não conta)
    ⚠ Para desligar nos testes: settings.RATELIMIT_ENABLED = False (o padrão é ligado).
    """
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if getattr(settings, 'RATELIMIT_ENABLED', True) and request.method in methods:
                user = getattr(request, 'user', None)
                if by == 'user' and user is not None and user.is_authenticated:
                    who = f'u{user.pk}'
                else:
                    who = f'ip{client_ip(request)}'
                if hit_limit(f'{scope}:{who}', limit, window_seconds):
                    logger.warning('Limite de pedidos: %s (%s) em %s', scope, who, request.path)
                    return render(request, '429.html', {'window_seconds': window_seconds}, status=429)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
