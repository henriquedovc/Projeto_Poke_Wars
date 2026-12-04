"""
Configurações do Poke Wars (Django 6.1).

Tudo que muda entre o PC e o servidor vem do arquivo .env (modelo em .env.example).
⚠ O .env NUNCA vai para o Git (está no .gitignore): ele guarda a SECRET_KEY e a senha do banco.

Antes do deploy, rode `python manage.py check --deploy` com o .env de produção: ele lista o que
ainda está inseguro. Passo a passo em PROJECT_CONTEXT_POKE_WARS.md (seção 6 / changelog "Segurança").

Docs: https://docs.djangoproject.com/en/6.1/ref/settings/
      https://docs.djangoproject.com/en/6.1/howto/deployment/checklist/
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


# ⚠ Linha vazia no .env (ex.: "ADMIN_URL=") conta como "não definido" e usa o padrão.
def env_str(name, default=''):
    return (os.getenv(name) or '').strip() or default


def env_bool(name, default=False):
    return env_str(name, str(default)).lower() in ('1', 'true', 'yes', 'sim')


def env_list(name, default=''):
    return [item.strip() for item in env_str(name, default).split(',') if item.strip()]


# ---------- básico ----------

# ⚠ DEBUG=True só no PC. Em produção mostra o código e as variáveis para qualquer um no erro.
DEBUG = env_bool('DEBUG', False)

SECRET_KEY = env_str('SECRET_KEY')
if not SECRET_KEY:
    # Sem chave o site não pode rodar: sessões e CSRF dependem dela.
    # Gerar uma: python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
    raise ImproperlyConfigured('Defina SECRET_KEY no arquivo .env (veja o .env.example).')

# Domínios que o site atende. No PC (DEBUG) já vem localhost; em produção é obrigatório.
# Ex.: ALLOWED_HOSTS=pokewars.com.br,www.pokewars.com.br
ALLOWED_HOSTS = env_list('ALLOWED_HOSTS', 'localhost,127.0.0.1,[::1]' if DEBUG else '')
# Origens HTTPS que podem mandar formulários (necessário atrás de proxy/HTTPS).
# Ex.: CSRF_TRUSTED_ORIGINS=https://pokewars.com.br,https://www.pokewars.com.br
CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS')


# ---------- apps e middleware ----------

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'jogadores',
    'pokedex',
    'battles',
    'shop',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'pokedex.middleware.StarterRequiredMiddleware',   # leva quem não tem inicial para a escolha
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django.middleware.csp.ContentSecurityPolicyMiddleware',   # cabeçalho CSP (SECURE_CSP abaixo)
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.template.context_processors.csp',   # {{ csp_nonce }} nos <script> do base.html
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'shop.context_processors.active_lure',
                'battles.context_processors.pvp_invites',   # selo de desafios PvP no cabeçalho
                'battles.context_processors.active_battle', # "Continuar batalha" no menu Jogar e na Equipe
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# Endereço do admin. Trocar em produção (ex.: ADMIN_URL=painel-8f3k/) tira o alvo óbvio de robôs.
# ⚠ Precisa terminar com "/". O site.js não faz navegação parcial em /admin/: com outro endereço,
#   a navegação parcial falha e o site.js recarrega a página inteira (funciona igual).
ADMIN_URL = env_str('ADMIN_URL', 'admin/')


# ---------- banco ----------

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME'),
        'USER': os.getenv('DB_USER'),
        'PASSWORD': os.getenv('DB_PASSWORD'),
        'HOST': os.getenv('DB_HOST'),
        'PORT': os.getenv('DB_PORT'),
        # Reaproveita a conexão entre pedidos (0 = abre uma por pedido, como antes)
        'CONN_MAX_AGE': int(env_str('DB_CONN_MAX_AGE', '0')),
        'CONN_HEALTH_CHECKS': True,
        # Banco na nuvem: DB_SSLMODE=require obriga conexão criptografada
        'OPTIONS': {'sslmode': env_str('DB_SSLMODE')} if env_str('DB_SSLMODE') else {},
    }
}


# ---------- cache (cooldown do gacha e limites de pedidos) ----------

# ⚠ 'locmem' (padrão) não é compartilhado entre processos. Em produção com vários workers use
#   CACHE_BACKEND=db e rode `python manage.py createcachetable` uma vez (cria a tabela django_cache).
if env_str('CACHE_BACKEND', 'locmem') == 'db':
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
                          'LOCATION': 'django_cache'}}
else:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

# Limite de pedidos (core/security.py). Desligado só nos testes que precisam de muitos cliques.
RATELIMIT_ENABLED = True
# Atrás de proxy: RATELIMIT_IP_HEADER=HTTP_X_FORWARDED_FOR (senão todo mundo tem o IP do proxy).
# ⚠ Só ligue se existir mesmo um proxy na frente: sem proxy o jogador inventa esse cabeçalho.
RATELIMIT_IP_HEADER = env_str('RATELIMIT_IP_HEADER')


# ---------- senhas e login ----------

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'home'
LOGOUT_REDIRECT_URL = 'login'


# ---------- HTTPS e cookies ----------

# Em produção (DEBUG=False) o padrão é exigir HTTPS. USE_HTTPS=False só para testar o modo
# produção no PC sem certificado.
USE_HTTPS = env_bool('USE_HTTPS', not DEBUG)
# Serviços como Render/Railway/Heroku entregam o HTTPS num proxy e avisam pelo cabeçalho
# X-Forwarded-Proto. Sem isto + USE_HTTPS, o site entra em loop de redirecionamento.
# ⚠ Só ligue (BEHIND_PROXY=True) se houver mesmo um proxy na frente.
if env_bool('BEHIND_PROXY', False):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

SECURE_SSL_REDIRECT = USE_HTTPS
SESSION_COOKIE_SECURE = USE_HTTPS
CSRF_COOKIE_SECURE = USE_HTTPS
# HSTS: o navegador passa a usar só HTTPS neste domínio. Comece baixo (1 h) e aumente
# (31536000 = 1 ano) quando tiver certeza de que o HTTPS está ok: depois não dá para voltar atrás.
SECURE_HSTS_SECONDS = int(env_str('SECURE_HSTS_SECONDS', '3600' if USE_HTTPS else '0'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', False)
SECURE_HSTS_PRELOAD = False

SESSION_COOKIE_HTTPONLY = True     # JavaScript não lê o cookie de sessão (protege de XSS)
CSRF_COOKIE_HTTPONLY = True        # o site.js manda o token pelo campo do formulário, não pelo cookie
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14   # login dura 2 semanas
X_FRAME_OPTIONS = 'DENY'           # ninguém coloca o site dentro de um iframe (clickjacking)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'

# Content-Security-Policy: o navegador só roda JavaScript deste site (arquivos em /static/ e os
# <script> do base.html que levam nonce="{{ csp_nonce }}"). Um XSS injetado não roda.
# ⚠ <script> novo direto num template precisa de nonce="{{ csp_nonce }}", senão é bloqueado.
#   Atributos onclick="..." também são bloqueados (use addEventListener num .js).
# Imagens/áudio/estilos ficam livres (sprites e gritos vêm do GitHub da PokeAPI; fontes do Google).
SECURE_CSP = {
    'script-src': [CSP.SELF, CSP.NONCE],
    'object-src': [CSP.NONE],
    'base-uri': [CSP.SELF],
    'form-action': [CSP.SELF],
    'frame-ancestors': [CSP.NONE],
}


# ---------- idioma e horário ----------

LANGUAGE_CODE = 'en-us'   # ⚠ em inglês: filtros como timeuntil saem em inglês (formatar na mão)
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True


# ---------- arquivos estáticos ----------

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
# Pasta para onde o `python manage.py collectstatic` copia tudo no deploy (fica fora do Git).
STATIC_ROOT = BASE_DIR / 'staticfiles'
# ⚠ Cache do navegador: ao mudar CSS/JS em static/, troque asset_v em templates/base.html.


# ---------- e-mail ----------

MAILERS = {
    'default': {
        'BACKEND': 'django.core.mail.backends.console.EmailBackend',
    },
}
# O jogo ainda não manda e-mail (não tem "esqueci a senha"), então o aviso do `check --deploy`
# sobre o e-mail de console fica desligado.
# ⚠ Ao criar recuperação de senha: configure um e-mail SMTP aqui e TIRE esta linha.
SILENCED_SYSTEM_CHECKS = ['mail.E001']


# ---------- logs ----------

# Avisos e erros vão para o console (o painel do serviço de deploy mostra). Inclui
# django.security (CSRF recusado, host inválido...) e o logger 'pokewars.security' (core/security.py).
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'WARNING'},
    'loggers': {
        'django.security': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        # 404 e 405 são avisos comuns (robôs procurando /wp-admin...): só registra erros 500
        'django.request': {'handlers': ['console'], 'level': 'ERROR', 'propagate': False},
    },
}
