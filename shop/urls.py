from django.urls import path

from . import views

urlpatterns = [
    path('loja/', views.shop_view, name='shop'),
    path('loja/comprar/<int:item_id>/', views.buy_item_view, name='shop_buy'),
]
