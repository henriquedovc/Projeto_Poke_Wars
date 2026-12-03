from django.conf import settings
from django.contrib.auth import login
from django.shortcuts import redirect, render

from core.security import client_ip, hit_limit, rate_limit

from .forms import RegistrationForm

# ⚠ Cada conta nova ganha moedas e pokébolas (shop/economy.py, kit inicial). Sem limite, alguém
#   criaria contas em série e passaria as moedas para a conta principal (perdendo apostas no PvP).
#   Por IP: no máximo 5 contas CRIADAS por dia e 30 envios do formulário por hora (erros de
#   digitação não gastam o limite de contas). Se mudar, atualize o PROJECT_CONTEXT.
ACCOUNTS_PER_IP, ACCOUNTS_WINDOW = 5, 24 * 60 * 60
REGISTER_POSTS, REGISTER_POSTS_WINDOW = 30, 60 * 60


@rate_limit('register-post', REGISTER_POSTS, REGISTER_POSTS_WINDOW, by='ip')
def register_view(request):
    if request.user.is_authenticated:
        return redirect('home')
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            if (getattr(settings, 'RATELIMIT_ENABLED', True)
                    and hit_limit(f'register-account:ip{client_ip(request)}', ACCOUNTS_PER_IP, ACCOUNTS_WINDOW)):
                form.add_error(None, 'Muitas contas criadas a partir desta rede hoje. Tente amanhã.')
            else:
                usuario = form.save()
                login(request, usuario)  # já loga automaticamente após criar a conta
                return redirect('choose_starter')   # primeiro passo do jogador novo
    else:
        form = RegistrationForm()
    return render(request, 'jogadores/register.html', {'form': form})
