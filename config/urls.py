from django.contrib import admin
from django.urls import path
from boutique import views

urlpatterns = [
    path('admin/meta/shop-baby/', views.shop_baby_status, name='shop_baby_status'),
    path('admin/meta/shop-baby/test-publish/', views.shop_baby_test_publish, name='shop_baby_test_publish'),
    path('admin/', admin.site.urls),
    path('', views.accueil, name='accueil'),
    path('annuaire/', views.annuaire_boutiques, name='annuaire_boutiques'),
    path('inscription/', views.inscription_vendeur, name='inscription'),
    path('verifier-code/', views.verifier_code, name='verifier_code'),
    path('connexion/', views.connexion_vendeur, name='connexion'),
    path('deconnexion/', views.deconnexion_vendeur, name='deconnexion'),
    path('vendeur/', views.tableau_bord_vendeur, name='vendeur'),
    path('vendeur/marketing/toggle-auto/', views.vendeur_toggle_auto_fb, name='vendeur_toggle_auto_fb'),
    path('vendeur/marketing/planifier-auto/', views.vendeur_planifier_tache_auto, name='vendeur_planifier_tache_auto'),
    path('vendeur/marketing/tache/<int:tache_id>/apercu/', views.vendeur_apercu_tache_fb, name='vendeur_apercu_tache_fb'),
    path('vendeur/marketing/tache/<int:tache_id>/approuver-canevas/', views.vendeur_approuver_canevas_fb, name='vendeur_approuver_canevas_fb'),
    path('vendeur/marketing/tache/<int:tache_id>/publier/', views.vendeur_publier_tache_manuelle, name='vendeur_publier_tache_manuelle'),
    path('vendeur/marketing/config-fb/', views.vendeur_config_fb, name='vendeur_config_fb'),
    path(
        'vendeur/meta/shop-baby/test-publish/',
        views.vendeur_shop_baby_test_publish,
        name='vendeur_shop_baby_test_publish',
    ),
    path('vendeur/fb/oauth/start/', views.vendeur_fb_oauth_start, name='vendeur_fb_oauth_start'),
    path('vendeur/fb/oauth/callback/', views.vendeur_fb_oauth_callback, name='vendeur_fb_oauth_callback'),
    path('vendeur/fb/oauth/select-page/', views.vendeur_fb_oauth_select_page, name='vendeur_fb_oauth_select_page'),
    path('vendeur/fb/deconnecter/', views.vendeur_fb_deconnecter, name='vendeur_fb_deconnecter'),
    path('b/<slug:boutique_slug>/', views.catalogue_boutique, name='catalogue'),
    path('boutique/<slug:boutique_slug>/', views.catalogue_boutique, name='catalogue_long'),
    path('produit/<int:produit_id>/avis/', views.ajouter_avis_produit, name='ajouter_avis_produit'),
    path('produit/<int:produit_id>/reserver/', views.reserver_produit, name='reserver_produit'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('assistant-ia/', views.assistant_ia_vue, name='assistant_ia'),
    path('politique-de-confidentialite/', views.politique_confidentialite, name='politique_confidentialite'),
]