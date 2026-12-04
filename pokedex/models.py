from django.db import models
from jogadores.models import PerfilJogador


class EspeciePokemon(models.Model):
    # ⚠ A ORDEM importa (da mais comum para a mais rara): shop/lures.py e battles/auto.py usam a
    #   posição na lista. As chaves ('comum'...) estão salvas no banco e repetidas em gacha.py,
    #   shop/economy.py, shop/lures.py, migração shop/0002 e nas classes CSS (.rarity--comum...).
    RARIDADE_CHOICES = [
        ('comum', 'Comum'),
        ('incomum', 'Incomum'),
        ('raro', 'Raro'),
        ('epico', 'Épico'),
        ('lendario', 'Lendário'),
        ('mitico', 'Mítico'),
    ]

    pokeapi_id = models.IntegerField(unique=True)
    nome = models.CharField(max_length=100)
    tipo_primario = models.CharField(max_length=50)
    tipo_secundario = models.CharField(max_length=50, blank=True, null=True)

    hp_base = models.IntegerField()
    ataque_base = models.IntegerField()
    defesa_base = models.IntegerField()
    ataque_especial_base = models.IntegerField()
    defesa_especial_base = models.IntegerField()
    velocidade_base = models.IntegerField()

    sprite_url = models.URLField(blank=True, null=True)   # PNG estático (popular_pokedex); fallback dos GIFs
    # GIFs animados (Pokémon Showdown, via PokeAPI sprites.other.showdown), preenchidos por popular_gifs.
    # Vazios = ainda não importados OU a PokeAPI não tem GIF (ex.: alguns Pokémon da Gen 9):
    #   o site usa sprite_url. ⚠ Nos templates/JS use as properties `sprite` e `sprite_costas`
    #   abaixo, não estes campos direto, para o fallback funcionar em todo lugar.
    # ⚠ Os GIFs têm tamanhos variados (38 a ~170 px, sem margem): o CSS usa object-fit: scale-down
    #   neles (regra img[src*="/showdown/"] no motion.css), para não esticar os pequenos.
    gif_frente_url = models.URLField(blank=True, null=True)
    gif_costas_url = models.URLField(blank=True, null=True)   # visto de costas: lado do jogador na batalha
    cry_url = models.URLField(blank=True, null=True)   # áudio .ogg do grito, preenchido por popular_cries
    # XP que essa espécie dá ao ser derrotada (base_experience da PokeAPI), preenchido por popular_experiencia
    experiencia_base = models.IntegerField(blank=True, null=True)
    # Peso em HECTOGRAMAS, como vem da PokeAPI (69 = 6,9 kg), preenchido por popular_peso.
    # Usado pelos golpes de peso (Low Kick, Grass Knot, Heavy Slam, Heat Crash) e pelo Sky Drop.
    # Vazio = ainda não importado: esses golpes usam poder 60 (ver battles/variable_power.py).
    peso = models.PositiveIntegerField(blank=True, null=True)

    # Dados da PokeAPI usados para calcular a raridade da espécie
    capture_rate = models.IntegerField(default=255)  # 0 (difícil) a 255 (fácil)
    is_legendary = models.BooleanField(default=False)
    is_mythical = models.BooleanField(default=False)
    raridade = models.CharField(max_length=20, choices=RARIDADE_CHOICES, default='comum')

    @property
    def sprite(self):
        """Imagem de frente para mostrar no site: GIF animado se houver, senão o PNG estático."""
        return self.gif_frente_url or self.sprite_url or ''

    @property
    def sprite_costas(self):
        """
        Imagem do lado do jogador na batalha: GIF de costas se houver; senão a de frente (o CSS
        espelha qualquer imagem do lado do jogador que não seja um GIF de costas).
        """
        return self.gif_costas_url or self.sprite

    @property
    def total_base(self):
        """Soma dos 6 atributos base (mostrada na carta da Pokédex)."""
        return (self.hp_base + self.ataque_base + self.defesa_base + self.ataque_especial_base
                + self.defesa_especial_base + self.velocidade_base)

    def __str__(self):
        return self.nome


class PokemonCapturado(models.Model):
    jogador = models.ForeignKey(PerfilJogador, on_delete=models.CASCADE, related_name='pokemons')
    especie = models.ForeignKey(EspeciePokemon, on_delete=models.CASCADE)
    apelido = models.CharField(max_length=100, blank=True, null=True)
    nivel = models.IntegerField(default=1)
    experiencia = models.PositiveIntegerField(default=0)   # XP total acumulado (ver battles/experience.py)
    data_captura = models.DateTimeField(auto_now_add=True)
    movimentos_atuais = models.ManyToManyField('Move', blank=True)

    # ⚠ Nomes dos IVs repetidos em IV_KEYS (shop/lures.py, battles/services.py, pokedex/starter.py)
    #   e em pokedex/gacha.py (sortear_ivs): renomear aqui = mudar lá também + migração.
    iv_hp = models.IntegerField(default=0)
    iv_ataque = models.IntegerField(default=0)
    iv_defesa = models.IntegerField(default=0)
    iv_ataque_especial = models.IntegerField(default=0)
    iv_defesa_especial = models.IntegerField(default=0)
    iv_velocidade = models.IntegerField(default=0)

    evolucoes = models.PositiveSmallIntegerField(default=0)  # quantas vezes esse pokemon já evoluiu

    # Equipe (fase 4): posição 1 a 6 na ordem de entrada na batalha; vazio = só na coleção.
    posicao_equipe = models.PositiveSmallIntegerField(null=True, blank=True)
    # Desmaiado até esse horário (cura grátis no Centro Pokémon). Vazio = pode batalhar.
    desmaiado_ate = models.DateTimeField(null=True, blank=True)

    @property
    def desmaiado(self):
        from django.utils import timezone
        return self.desmaiado_ate is not None and self.desmaiado_ate > timezone.now()

    @property
    def minutos_para_cura(self):
        """Minutos (arredondados para cima) até a cura grátis. 0 = não está desmaiado."""
        from math import ceil
        from django.utils import timezone
        if not self.desmaiado:
            return 0
        return ceil((self.desmaiado_ate - timezone.now()).total_seconds() / 60)

    def __str__(self):
        nome_exibido = self.apelido if self.apelido else self.especie.nome
        return f"{nome_exibido} (Nv. {self.nivel}) - {self.jogador.usuario.username}"

class Move(models.Model):
    CATEGORIA_CHOICES = [
        ('fisico', 'Físico'),
        ('especial', 'Especial'),
        ('status', 'Status'),
    ]

    pokeapi_id = models.IntegerField(unique=True)
    nome = models.CharField(max_length=100)
    tipo = models.CharField(max_length=50)
    categoria = models.CharField(max_length=20, choices=CATEGORIA_CHOICES)
    poder = models.IntegerField(null=True, blank=True)      # golpes de status não têm poder
    precisao = models.IntegerField(null=True, blank=True)   # alguns golpes sempre acertam (null)
    pp = models.IntegerField(default=10)
    prioridade = models.IntegerField(default=0)              # usado depois pra ordem de turno

    # ---- Efeitos do golpe (preenchidos pelo comando popular_efeitos_golpes, campo "meta" da PokeAPI) ----
    efeitos_importados = models.BooleanField(default=False)   # o comando já passou por este golpe?
    alvo = models.CharField(max_length=40, blank=True, default='')            # ex.: 'user', 'selected-pokemon'
    categoria_efeito = models.CharField(max_length=40, blank=True, default='')  # ex.: 'damage+ailment', 'net-good-stats'
    efeito_status = models.CharField(max_length=30, blank=True, default='')   # ex.: 'paralysis', 'burn', 'sleep'
    chance_status = models.PositiveSmallIntegerField(default=0)    # % de causar o efeito (0 = sempre, em golpe de status)
    mudancas_atributo = models.JSONField(default=list, blank=True)  # ex.: [{"stat": "attack", "change": -1}]
    chance_atributo = models.PositiveSmallIntegerField(default=0)  # % de mudar atributo (0 = sempre, em golpe de status)
    dreno = models.SmallIntegerField(default=0)          # % do dano que volta como HP (negativo = dano de recuo)
    cura = models.SmallIntegerField(default=0)           # % do HP máximo que o golpe cura (ex.: Recover = 50)
    chance_recuo = models.PositiveSmallIntegerField(default=0)   # % de o alvo "recuar" e perder a vez (flinch)
    taxa_critico = models.PositiveSmallIntegerField(default=0)   # 0 = normal, 1+ = crítico mais fácil
    min_golpes = models.PositiveSmallIntegerField(null=True, blank=True)  # golpes que acertam várias vezes
    max_golpes = models.PositiveSmallIntegerField(null=True, blank=True)

    def __str__(self):
        return self.nome


class Evolucao(models.Model):
    """
    Uma seta da cadeia de evolução da PokeAPI: especie_origem evolui para especie_destino.
    Preenchido pelo comando popular_evolucoes. As regras de quando evoluir ficam em
    pokedex/evolution.py.
    """
    GATILHO_CHOICES = [
        ('level-up', 'Subir de nível'),
        ('use-item', 'Usar item'),
        ('trade', 'Troca'),
        ('shed', 'Muda (Shedinja)'),
        ('other', 'Outro'),
    ]

    especie_origem = models.ForeignKey(EspeciePokemon, on_delete=models.CASCADE, related_name='evolucoes_seguintes')
    especie_destino = models.ForeignKey(EspeciePokemon, on_delete=models.CASCADE, related_name='evolucoes_anteriores')
    gatilho = models.CharField(max_length=20, choices=GATILHO_CHOICES)
    nivel_minimo = models.PositiveSmallIntegerField(null=True, blank=True)   # só nas evoluções por nível
    item = models.CharField(max_length=60, blank=True, default='')            # ex.: 'water-stone' (gatilho use-item)
    # Condições extras do jogo oficial, guardadas como vieram (amizade, horário, golpe conhecido...).
    # Ex.: {"min_happiness": 220, "time_of_day": "day"}
    condicoes = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = ('especie_origem', 'especie_destino')
        verbose_name = 'evolução'
        verbose_name_plural = 'evoluções'

    def __str__(self):
        return f"{self.especie_origem.nome} -> {self.especie_destino.nome} ({self.gatilho})"


class EspecieMovimento(models.Model):
    """Define em que nível uma espécie aprende um golpe (learnset)."""
    especie = models.ForeignKey(EspeciePokemon, on_delete=models.CASCADE, related_name='movimentos_aprendiveis')
    movimento = models.ForeignKey(Move, on_delete=models.CASCADE)
    nivel_aprendizado = models.IntegerField()

    class Meta:
        unique_together = ('especie', 'movimento')

    def __str__(self):
        return f"{self.especie.nome} aprende {self.movimento.nome} no nível {self.nivel_aprendizado}"
