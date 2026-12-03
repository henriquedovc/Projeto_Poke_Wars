from django.contrib import admin

from .models import (AutoBattleRun, AutoBattleSettings, Battle, BattleAction, BattleParticipant,
                     PvpChallenge)


class BattleParticipantInline(admin.TabularInline):
    model = BattleParticipant
    extra = 0


class BattleActionInline(admin.TabularInline):
    model = BattleAction
    extra = 0
    fields = ('turn', 'order', 'attacker', 'move_name', 'hit', 'damage',
              'critical', 'effectiveness', 'target_hp_after')
    readonly_fields = fields


@admin.register(Battle)
class BattleAdmin(admin.ModelAdmin):
    list_display = ('id', 'mode', 'status', 'turn', 'winner_side', 'created_at')
    list_filter = ('mode', 'status')
    inlines = [BattleParticipantInline, BattleActionInline]


@admin.register(AutoBattleSettings)
class AutoBattleSettingsAdmin(admin.ModelAdmin):
    list_display = ('player', 'encounters')


@admin.register(AutoBattleRun)
class AutoBattleRunAdmin(admin.ModelAdmin):
    list_display = ('id', 'player', 'requested', 'stop_reason', 'created_at')
    list_filter = ('stop_reason',)


@admin.register(PvpChallenge)
class PvpChallengeAdmin(admin.ModelAdmin):
    list_display = ('challenger', 'opponent', 'wager', 'status', 'battle', 'created_at')
    list_filter = ('status',)
