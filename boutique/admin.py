from django.contrib import admin
from .models import (
    AvisProduit,
    CodeVerification,
    ProfilBoutique,
    Produit,
    Reservation,
    TacheMarketing,
)


@admin.register(ProfilBoutique)
class ProfilBoutiqueAdmin(admin.ModelAdmin):
    list_display = ('nom', 'secteur', 'user', 'auto_publier_fb', 'facebook_page_id', 'vues')
    list_filter = ('secteur', 'auto_publier_fb')
    search_fields = ('nom', 'slug', 'user__username', 'facebook_page_id')


admin.site.register(Produit)
admin.site.register(Reservation)


@admin.register(AvisProduit)
class AvisProduitAdmin(admin.ModelAdmin):
    list_display = ('produit', 'utilisateur', 'note', 'date_creation')
    list_filter = ('note', 'date_creation')
    search_fields = ('produit__nom', 'utilisateur__username', 'commentaire')


@admin.register(TacheMarketing)
class TacheMarketingAdmin(admin.ModelAdmin):
    list_display = ('titre', 'boutique', 'type_tache', 'statut', 'date_prevue', 'cree_le')
    list_filter = ('type_tache', 'statut', 'date_prevue')
    search_fields = ('titre', 'contenu', 'boutique__nom', 'erreur_log')
    ordering = ('-date_prevue',)


@admin.register(CodeVerification)
class CodeVerificationAdmin(admin.ModelAdmin):
    list_display = ('email', 'utilisateur', 'utilise', 'tentatives', 'expire_le')
    list_filter = ('utilise',)
    search_fields = ('email', 'utilisateur__username')
