import base64
import io
import json
import secrets
from urllib.parse import urlencode
from urllib.request import urlopen

from google import genai
from google.genai import types
from PIL import Image, ImageOps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Avg, Count, F, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .crypto_fb import TokenEncryptionError, chiffrer_token_fb, dechiffrer_token_fb
from .forms import AvisProduitForm, InscriptionVendeurForm
from .meta_client import MetaClientError, get_shop_baby_info, publish_shop_baby_post
from .models import AvisProduit, CodeVerification, ProfilBoutique, Produit, Reservation, TacheMarketing
from .services_marketing import (
    executer_tache_manuelle,
    planifier_publication_produit,
    planifier_tache_auto,
)
from .utils_otp import envoyer_otp_inscription


def _entier(valeur, defaut=0):
    try:
        return max(0, int(valeur))
    except (TypeError, ValueError):
        return defaut


def alleger_image_b64(image_file):
    """Compresse et redimensionne en JPEG léger ; retourne '' en cas d'échec."""
    try:
        img = Image.open(image_file)
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        img.thumbnail((800, 800))
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=75, optimize=True)
        encoded = base64.b64encode(buffer.getvalue()).decode("utf-8")
        return f"data:image/jpeg;base64,{encoded}"
    except Exception:
        return ""


def _get_client_ip(request):
    """Récupère l'IP réelle du client derrière un reverse proxy (Render)."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR") or "unknown"


def _get_profil_vendeur(user):
    profil, _ = ProfilBoutique.objects.get_or_create(
        user=user,
        defaults={"nom": f"Boutique de {user.username}", "whatsapp": ""},
    )
    return profil


def _fb_app_id():
    return (getattr(settings, "FACEBOOK_APP_ID", "") or "").strip()


def _fb_app_secret():
    return (getattr(settings, "FACEBOOK_APP_SECRET", "") or "").strip()


def _fb_graph_version():
    return (getattr(settings, "FACEBOOK_GRAPH_VERSION", "v27.0") or "v27.0").strip() or "v27.0"


def _fb_fetch_json(url):
    with urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def accueil(request):
    """Gère l'arrivée sur la racine du site (/) en excluant la boutique admin."""
    if request.user.is_authenticated and not request.user.is_superuser:
        return redirect("vendeur")

    boutiques = ProfilBoutique.objects.exclude(user__is_superuser=True).order_by("-id")

    if not boutiques.exists():
        return render(request, "boutique/annuaire_boutiques.html", {
            "secteurs": ProfilBoutique.SECTEURS
        })

    if boutiques.count() == 1:
        return redirect("catalogue", boutique_slug=boutiques.first().slug)

    return render(request, "boutique/annuaire_boutiques.html", {
        "boutiques": boutiques,
        "secteurs": ProfilBoutique.SECTEURS
    })


def annuaire_boutiques(request):
    """Affiche toujours la liste complète de toutes les boutiques marchandes."""
    boutiques = ProfilBoutique.objects.exclude(user__is_superuser=True).order_by("-id")
    return render(request, "boutique/annuaire_boutiques.html", {
        "boutiques": boutiques,
        "secteurs": ProfilBoutique.SECTEURS
    })


def inscription_vendeur(request):
    """Gère l'inscription d'un marchand, envoie un OTP par e-mail et bloque l'accès avant validation."""
    if request.user.is_authenticated:
        return redirect("vendeur")

    if request.method == "POST":
        form = InscriptionVendeurForm(request.POST)
        nom_boutique = request.POST.get("nom_boutique")
        secteur = request.POST.get("secteur", "TELECOM")
        whatsapp = request.POST.get("whatsapp")

        if form.is_valid():
            user = form.save(commit=False)
            user.email = form.cleaned_data["email"]
            user.is_active = False
            user.save()

            ProfilBoutique.objects.create(
                user=user,
                nom=nom_boutique or f"Boutique de {user.username}",
                secteur=secteur,
                whatsapp=whatsapp or "",
            )

            otp_ok = True
            try:
                envoyer_otp_inscription(user, user.email)
            except Exception:
                otp_ok = False
                messages.warning(
                    request,
                    "Compte créé, mais l'envoi de l'e-mail a échoué. Cliquez sur Renvoyer le code.",
                )

            request.session["pending_otp_user_id"] = user.id
            if otp_ok:
                messages.info(request, f"Un code à 6 chiffres a été envoyé à {user.email}.")
            return redirect("verifier_code")
    else:
        form = InscriptionVendeurForm()

    return render(
        request,
        "boutique/inscription.html",
        {"form": form, "secteurs": ProfilBoutique.SECTEURS},
    )


def verifier_code(request):
    """Valide le code OTP à 6 chiffres et active le compte avant redirection vers connexion."""
    user_id = request.session.get("pending_otp_user_id")
    if not user_id:
        messages.error(request, "Aucune inscription en attente de vérification.")
        return redirect("inscription")

    user = get_object_or_404(User, pk=user_id)
    if user.is_active:
        request.session.pop("pending_otp_user_id", None)
        messages.success(request, "Votre compte est déjà vérifié. Connectez-vous.")
        return redirect("connexion")

    dernier_otp = (
        CodeVerification.objects.filter(utilisateur=user, utilise=False)
        .order_by("-cree_le")
        .first()
    )

    if request.method == "POST":
        action = request.POST.get("action", "verifier")

        if action == "renvoyer":
            if dernier_otp:
                ecart = (timezone.now() - dernier_otp.dernier_envoi_le).total_seconds()
                reste = int(CodeVerification.COOLDOWN_SECONDES - ecart)
                if reste > 0:
                    messages.warning(
                        request,
                        f"Patientez {reste} secondes avant de renvoyer un code.",
                    )
                    return redirect("verifier_code")
            try:
                envoyer_otp_inscription(user, user.email)
                messages.success(request, "Un nouveau code a été envoyé.")
            except Exception:
                messages.error(request, "Impossible d'envoyer l'e-mail pour le moment.")
            return redirect("verifier_code")

        code_saisi = request.POST.get("code", "").strip()
        if not dernier_otp or dernier_otp.est_expire():
            messages.error(request, "Code expiré. Cliquez sur Renvoyer le code.")
            return redirect("verifier_code")

        if dernier_otp.tentatives >= CodeVerification.MAX_TENTATIVES:
            messages.error(
                request,
                "Nombre maximal de tentatives atteint. Renvoyez un nouveau code.",
            )
            return redirect("verifier_code")

        if dernier_otp.verifier_code(code_saisi):
            user.is_active = True
            user.save(update_fields=["is_active"])
            request.session.pop("pending_otp_user_id", None)
            messages.success(
                request,
                "Compte vérifié avec succès ! Connectez-vous avec vos identifiants.",
            )
            return redirect("connexion")

        restantes = CodeVerification.MAX_TENTATIVES - dernier_otp.tentatives
        messages.error(
            request,
            f"Code invalide. Il vous reste {restantes} tentative(s).",
        )

    return render(
        request,
        "boutique/verifier_code.html",
        {"email": user.email, "dernier_otp": dernier_otp},
    )


def connexion_vendeur(request):
    """Gère la connexion des marchands existants en vérifiant le mot de passe avant l'OTP."""
    if request.user.is_authenticated:
        return redirect("vendeur")

    if request.method == "POST":
        username_saisi = request.POST.get("username", "").strip()
        password_saisi = request.POST.get("password", "")
        user_inactif = User.objects.filter(
            username__iexact=username_saisi,
            is_active=False,
        ).first()
        if user_inactif and user_inactif.check_password(password_saisi):
            a_otp_en_cours = CodeVerification.objects.filter(
                utilisateur=user_inactif,
                utilise=False,
            ).exists()
            if a_otp_en_cours:
                request.session["pending_otp_user_id"] = user_inactif.id
                messages.warning(
                    request,
                    "Votre compte n'est pas encore vérifié. Saisissez le code reçu par e-mail.",
                )
                return redirect("verifier_code")
            messages.error(request, "Ce compte est désactivé. Contactez le support.")
            return redirect("connexion")

        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect("vendeur")
    else:
        form = AuthenticationForm()

    return render(request, "boutique/connexion.html", {"form": form})


def deconnexion_vendeur(request):
    """Déconnecte le marchand et redirige vers l'accueil."""
    logout(request)
    return redirect("accueil")


@login_required(login_url="connexion")
def tableau_bord_vendeur(request):
    """Tableau de bord sécurisé du marchand pour gérer sa boutique, ses produits, ses commandes et ses stats."""
    profil = _get_profil_vendeur(request.user)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "maj_profil":
            profil.nom = request.POST.get("nom", profil.nom)
            profil.secteur = request.POST.get("secteur", profil.secteur)
            profil.whatsapp = request.POST.get("whatsapp", profil.whatsapp)
            profil.infos_livraison = request.POST.get("infos_livraison", profil.infos_livraison)
            profil.save()
            messages.success(request, "Informations de la boutique mises à jour.")
            return redirect("vendeur")

        elif action == "ajouter_produit":
            img_b64 = ""
            image_upload = request.FILES.get("image")
            if image_upload:
                img_b64 = alleger_image_b64(image_upload)

            produit = Produit.objects.create(
                boutique=profil,
                nom=request.POST.get("nom"),
                categorie=request.POST.get("categorie", "SMART_PHONE"),
                prix=request.POST.get("prix"),
                stock=_entier(request.POST.get("stock"), 1),
                caracteristiques=request.POST.get("caracteristiques", ""),
                image_base64=img_b64,
            )
            if profil.auto_publier_fb:
                planifier_publication_produit(produit)
                messages.success(request, "Article ajouté et tâche Facebook planifiée automatiquement.")
            else:
                messages.success(request, "Article ajouté au catalogue.")

            if image_upload and not img_b64:
                messages.warning(
                    request,
                    "Article enregistré, mais la photo n'a pas pu être traitée.",
                )
            return redirect("vendeur")

        elif action == "maj_stock":
            prod = get_object_or_404(Produit, id=request.POST.get("produit_id"), boutique=profil)
            prod.stock = _entier(request.POST.get("nouveau_stock"), prod.stock)
            prod.save()
            messages.success(request, f"Stock mis à jour pour {prod.nom}.")
            return redirect("vendeur")

        elif action == "supprimer_produit":
            prod = get_object_or_404(Produit, id=request.POST.get("produit_id"), boutique=profil)
            prod.delete()
            messages.success(request, "Article supprimé.")
            return redirect("vendeur")

        elif action == "marquer_traitee":
            res = get_object_or_404(Reservation, id=request.POST.get("reservation_id"), produit__boutique=profil)
            res.traitee = not res.traitee
            res.save()
            return redirect("vendeur")

        elif action == "supprimer_avis":
            avis = get_object_or_404(AvisProduit, id=request.POST.get("avis_id"), produit__boutique=profil)
            avis.delete()
            messages.success(request, "Avis supprimé.")
            filtre_avis = request.POST.get("filtre_avis", "tous")
            page_avis_num = request.POST.get("page_avis", "1")
            return redirect(f"{reverse('vendeur')}?filtre_avis={filtre_avis}&page_avis={page_avis_num}#section-avis")

    produits = profil.produits.all().order_by("-date_ajout")
    reservations = Reservation.objects.filter(produit__boutique=profil).order_by("-date_reservation")

    taches_marketing = (
        TacheMarketing.objects.select_related("produit")
        .filter(boutique=profil)
        .order_by("-date_prevue", "-id")[:15]
    )

    avis_qs = AvisProduit.objects.filter(produit__boutique=profil)
    stats_avis = avis_qs.aggregate(
        total=Count("id"),
        moyenne_globale=Avg("note"),
        nb_comptes=Count("id", filter=Q(utilisateur__isnull=False)),
        moyenne_comptes=Avg("note", filter=Q(utilisateur__isnull=False)),
        nb_anonymes=Count("id", filter=Q(utilisateur__isnull=True)),
        moyenne_anonymes=Avg("note", filter=Q(utilisateur__isnull=True)),
        note_5=Count("id", filter=Q(note=5)),
        note_4=Count("id", filter=Q(note=4)),
        note_3=Count("id", filter=Q(note=3)),
        note_2=Count("id", filter=Q(note=2)),
        note_1=Count("id", filter=Q(note=1)),
    )

    total_avis = stats_avis["total"] or 0
    nb_anonymes = stats_avis["nb_anonymes"] or 0
    part_anonymes = round((nb_anonymes / total_avis) * 100, 1) if total_avis else 0.0
    taux_engagement = (
        round((total_avis / profil.vues) * 100, 2) if profil.vues else 0.0
    )

    produits_sans_avis = (
        profil.produits.annotate(nb_avis=Count("avis"))
        .filter(nb_avis=0, stock__gt=0)
        .order_by("-date_ajout")[:5]
    )

    filtre_avis = request.GET.get("filtre_avis", "tous")
    if filtre_avis not in ("tous", "comptes", "anonymes", "bas"):
        filtre_avis = "tous"

    avis_filtre_qs = avis_qs.select_related("produit", "utilisateur").order_by("-date_creation")
    if filtre_avis == "comptes":
        avis_filtre_qs = avis_filtre_qs.filter(utilisateur__isnull=False)
    elif filtre_avis == "anonymes":
        avis_filtre_qs = avis_filtre_qs.filter(utilisateur__isnull=True)
    elif filtre_avis == "bas":
        avis_filtre_qs = avis_filtre_qs.filter(note__lte=2)

    paginator_avis = Paginator(avis_filtre_qs, 5)
    page_avis = paginator_avis.get_page(request.GET.get("page_avis"))

    fb_pages_candidates = [
        {"id": p.get("id"), "name": p.get("name")}
        for p in request.session.get("fb_oauth_pages", [])
        if p.get("id")
    ]
    fb_oauth_actif = bool(_fb_app_id())

    return render(request, "boutique/vendeur.html", {
        "profil": profil,
        "boutique": profil,
        "produits": produits,
        "produits_vendeur": produits[:30],
        "reservations": reservations,
        "taches_marketing": taches_marketing,
        "secteurs": ProfilBoutique.SECTEURS,
        "categories": Produit.CATEGORIES,
        "stats_avis": stats_avis,
        "part_anonymes": part_anonymes,
        "taux_engagement": taux_engagement,
        "produits_sans_avis": produits_sans_avis,
        "page_avis": page_avis,
        "filtre_avis": filtre_avis,
        "fb_pages_candidates": fb_pages_candidates,
        "fb_oauth_actif": fb_oauth_actif,
    })


@login_required(login_url="connexion")
def vendeur_fb_oauth_start(request):
    """Lance la connexion OAuth Meta pour relier une Page Facebook en 1 clic."""
    app_id = _fb_app_id()
    if not app_id:
        messages.warning(
            request,
            "La connexion Facebook en 1 clic n'est pas encore activée. Utilisez la zone support ci-dessous.",
        )
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    state = secrets.token_urlsafe(24)
    request.session["fb_oauth_state"] = state
    redirect_uri = request.build_absolute_uri(reverse("vendeur_fb_oauth_callback"))

    query = urlencode({
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": "pages_show_list,pages_manage_posts,pages_read_engagement",
        "response_type": "code",
    })
    return redirect(f"https://www.facebook.com/{_fb_graph_version()}/dialog/oauth?{query}")


@login_required(login_url="connexion")
def vendeur_fb_oauth_callback(request):
    """Récupère les Pages Facebook du commerçant après autorisation OAuth."""
    profil = _get_profil_vendeur(request.user)
    expected_state = request.session.pop("fb_oauth_state", None)
    state = request.GET.get("state")

    if request.GET.get("error"):
        messages.warning(request, "Connexion Facebook annulée.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    if not expected_state or state != expected_state:
        messages.error(request, "Session de connexion Facebook expirée. Réessayez.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    code = (request.GET.get("code") or "").strip()
    app_id = _fb_app_id()
    app_secret = _fb_app_secret()
    if not code or not app_id or not app_secret:
        messages.error(request, "Configuration Meta incomplète côté serveur.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    redirect_uri = request.build_absolute_uri(reverse("vendeur_fb_oauth_callback"))
    version = _fb_graph_version()

    try:
        token_url = (
            f"https://graph.facebook.com/{version}/oauth/access_token?"
            + urlencode({
                "client_id": app_id,
                "client_secret": app_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            })
        )
        token_data = _fb_fetch_json(token_url)
        user_token = token_data.get("access_token")
        if not user_token:
            raise ValueError("Jeton utilisateur absent.")

        accounts_url = (
            f"https://graph.facebook.com/{version}/me/accounts?"
            + urlencode({"access_token": user_token, "fields": "id,name,access_token"})
        )
        accounts_data = _fb_fetch_json(accounts_url)
        pages = [
            {
                "id": str(pg.get("id", "")).strip(),
                "name": (pg.get("name") or "Page Facebook").strip(),
                "token_chiffre": chiffrer_token_fb((pg.get("access_token") or "").strip()),
            }
            for pg in accounts_data.get("data", [])
            if pg.get("id") and pg.get("access_token")
        ]
    except TokenEncryptionError as exc:
        messages.error(request, str(exc))
        return redirect(f"{reverse('vendeur')}#marketing-facebook")
    except Exception:
        messages.error(request, "Impossible de récupérer vos Pages Facebook pour le moment.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    if not pages:
        messages.warning(request, "Aucune Page Facebook administrée n'a été trouvée sur ce compte.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    if len(pages) == 1:
        page = pages[0]
        profil.facebook_page_id = page["id"]
        if hasattr(profil, "facebook_page_name"):
            profil.facebook_page_name = page["name"]
        profil.facebook_page_token = page["token_chiffre"]
        fields = ["facebook_page_id", "facebook_page_token"]
        if hasattr(profil, "facebook_page_name"):
            fields.append("facebook_page_name")
        profil.save(update_fields=fields)

        messages.success(request, f"Page « {page['name']} » reliée à votre boutique.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    request.session["fb_oauth_pages"] = pages
    messages.info(request, "Choisissez la Page Facebook à relier à votre boutique.")
    return redirect(f"{reverse('vendeur')}#marketing-facebook")


@login_required(login_url="connexion")
@require_POST
def vendeur_fb_oauth_select_page(request):
    """Enregistre la Page choisie par le commerçant après OAuth."""
    profil = _get_profil_vendeur(request.user)
    page_id = (request.POST.get("page_id") or "").strip()
    pages = request.session.get("fb_oauth_pages") or []
    choisie = next((p for p in pages if str(p.get("id")) == page_id), None)

    token_chiffre = (choisie or {}).get("token_chiffre") or ""
    if not choisie or not token_chiffre:
        messages.error(request, "Sélection invalide. Relancez la connexion Facebook.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    try:
        dechiffrer_token_fb(token_chiffre)
    except TokenEncryptionError as exc:
        messages.error(request, str(exc))
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    profil.facebook_page_id = choisie["id"]
    if hasattr(profil, "facebook_page_name"):
        profil.facebook_page_name = choisie.get("name") or "Page Facebook"
    profil.facebook_page_token = token_chiffre
    fields = ["facebook_page_id", "facebook_page_token"]
    if hasattr(profil, "facebook_page_name"):
        fields.append("facebook_page_name")
    profil.save(update_fields=fields)

    request.session.pop("fb_oauth_pages", None)
    messages.success(request, f"Page « {choisie.get('name', 'Page Facebook')} » reliée à votre boutique.")
    return redirect(f"{reverse('vendeur')}#marketing-facebook")


@login_required(login_url="connexion")
@require_POST
def vendeur_fb_deconnecter(request):
    """Déconnecte la Page Facebook et supprime le jeton chiffré."""
    profil = _get_profil_vendeur(request.user)
    profil.facebook_page_id = None
    profil.facebook_page_token = None
    fields = ["facebook_page_id", "facebook_page_token"]
    if hasattr(profil, "facebook_page_name"):
        profil.facebook_page_name = ""
        fields.append("facebook_page_name")
    profil.save(update_fields=fields)
    request.session.pop("fb_oauth_pages", None)
    messages.success(request, "Page Facebook déconnectée.")
    return redirect(f"{reverse('vendeur')}#marketing-facebook")


@login_required(login_url="connexion")
@require_POST
def vendeur_toggle_auto_fb(request):
    profil = _get_profil_vendeur(request.user)
    profil.auto_publier_fb = not bool(profil.auto_publier_fb)
    profil.save(update_fields=["auto_publier_fb"])
    etat = "activée" if profil.auto_publier_fb else "désactivée"
    messages.success(request, f"Publication automatique Facebook {etat}.")
    return redirect(f"{reverse('vendeur')}#marketing-facebook")


@login_required(login_url="connexion")
@require_POST
def vendeur_planifier_tache_auto(request):
    profil = _get_profil_vendeur(request.user)
    produit_id = (request.POST.get("produit_id") or "").strip()
    titre_libre = (request.POST.get("titre") or "").strip()
    contenu_libre = (request.POST.get("contenu") or "").strip()

    if produit_id:
        produit = get_object_or_404(Produit, pk=produit_id, boutique=profil)
        tache = planifier_publication_produit(produit)
        messages.success(
            request,
            f"Tâche auto créée pour « {produit.nom} » (#{tache.pk}).",
        )
    else:
        if not contenu_libre:
            messages.error(request, "Choisis un produit ou saisis un texte court.")
            return redirect(f"{reverse('vendeur')}#marketing-facebook")
        tache = planifier_tache_auto(
            profil,
            titre=titre_libre or f"Promo {profil.nom}",
            contenu=contenu_libre,
        )
        messages.success(request, f"Tâche auto créée (#{tache.pk}).")

    return redirect(f"{reverse('vendeur')}#marketing-facebook")


@login_required(login_url="connexion")
@require_POST
def vendeur_publier_tache_manuelle(request, tache_id: int):
    profil = _get_profil_vendeur(request.user)
    forcer = request.POST.get("forcer") == "1"

    try:
        resultat = executer_tache_manuelle(
            tache_id,
            boutique=profil,
            forcer_publication=forcer,
        )
    except TacheMarketing.DoesNotExist:
        messages.error(request, "Tâche introuvable sur ta boutique.")
        return redirect(f"{reverse('vendeur')}#marketing-facebook")

    if resultat.get("ok"):
        messages.success(request, f"Tâche #{tache_id} traitée (statut : {resultat.get('statut')}).")
    else:
        err = resultat.get("erreur_log") or "Échec de publication."
        messages.warning(request, f"Tâche #{tache_id} en échec : {err}")

    return redirect(f"{reverse('vendeur')}#marketing-facebook")


def _est_bot(request):
    """Ignore les requêtes non-GET, le préchargement et les crawlers courants."""
    if request.method != "GET":
        return True
    if request.headers.get("Sec-Purpose") in ("prefetch", "prerender"):
        return True
    ua = (request.META.get("HTTP_USER_AGENT") or "").lower()
    return any(
        mot in ua
        for mot in ("bot", "crawler", "spider", "preview", "curl", "python-requests")
    )


def catalogue_boutique(request, boutique_slug):
    """Affiche la vitrine publique d'une boutique avec compteur de vues dédupliqué, notes et pagination."""
    profil = get_object_or_404(ProfilBoutique, slug=boutique_slug)

    est_proprietaire = (
        request.user.is_authenticated and profil.user_id == request.user.id
    )

    if not est_proprietaire and not _est_bot(request):
        ttl_secondes = 86400  # 24 h
        now = timezone.now().timestamp()

        session_key = f"boutique_vue_{profil.pk}"
        derniere_vue_session = request.session.get(session_key, 0)
        deja_compte_session = (now - derniere_vue_session) < ttl_secondes

        deja_compte_user = False
        cache_user_key = None
        if request.user.is_authenticated:
            cache_user_key = f"boutique_vue_u_{profil.pk}_{request.user.pk}"
            deja_compte_user = cache.get(cache_user_key) is not None

        if not deja_compte_session and not deja_compte_user:
            ProfilBoutique.objects.filter(pk=profil.pk).update(vues=F("vues") + 1)
            profil.refresh_from_db()
            request.session[session_key] = now
            if cache_user_key:
                cache.set(cache_user_key, 1, timeout=ttl_secondes)

    produits_list = (
        profil.produits.annotate(
            note_moyenne=Avg("avis__note"),
            nb_avis=Count("avis"),
        )
        .order_by("-date_ajout")
    )

    paginator = Paginator(produits_list, 12)
    page_number = request.GET.get("page")
    produits = paginator.get_page(page_number)

    return render(request, "boutique/catalogue.html", {
        "profil": profil,
        "produits": produits,
        "total_produits": paginator.count,
    })


def ajouter_avis_produit(request, produit_id):
    """Permet à un client (connecté ou anonyme) d'ajouter ou modifier son avis sur un produit."""
    produit = get_object_or_404(Produit, pk=produit_id)

    if request.user.is_authenticated and produit.boutique.user_id == request.user.id:
        messages.warning(request, "Vous ne pouvez pas noter vos propres produits.")
        return redirect("catalogue", boutique_slug=produit.boutique.slug)

    avis_existant = None

    if request.user.is_authenticated:
        avis_existant = AvisProduit.objects.filter(
            produit=produit,
            utilisateur=request.user,
        ).first()

    if request.method == "POST":
        ip = _get_client_ip(request)
        rate_key = f"avis_anon_{produit.pk}_{ip}"
        session_key = f"avis_poste_{produit.pk}"

        if not request.user.is_authenticated:
            if request.session.get(session_key) or cache.get(rate_key):
                messages.warning(
                    request,
                    "Vous avez déjà soumis un avis récent pour ce produit.",
                )
                return redirect("catalogue", boutique_slug=produit.boutique.slug)

        form = AvisProduitForm(request.POST, instance=avis_existant)
        if form.is_valid():
            avis = form.save(commit=False)
            avis.produit = produit
            avis.utilisateur = request.user if request.user.is_authenticated else None
            avis.save()

            if not request.user.is_authenticated:
                request.session[session_key] = True
                cache.set(rate_key, 1, timeout=900)  # 15 min

            messages.success(
                request,
                "Votre avis a bien été mis à jour." if avis_existant else "Merci pour votre avis !",
            )
            return redirect("catalogue", boutique_slug=produit.boutique.slug)
    else:
        form = AvisProduitForm(instance=avis_existant)

    return render(
        request,
        "boutique/formulaire_avis.html",
        {"produit": produit, "form": form, "avis_existant": avis_existant},
    )


def appeler_gemini(instruction, prompt_complet, api_key):
    """Interroge l'API Google Gemini avec gestion de l'historique et des instructions."""
    modeles = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.1-flash-lite",
    ]

    client = genai.Client(api_key=api_key)
    derniere_erreur = ""

    for modele in modeles:
        try:
            response = client.models.generate_content(
                model=modele,
                contents=prompt_complet,
                config=types.GenerateContentConfig(
                    system_instruction=instruction,
                    max_output_tokens=250,
                    temperature=0.6,
                )
            )
            if response and response.text:
                return True, response.text.strip()
        except Exception as e:
            derniere_erreur = f"[{modele}] {str(e)}"
            continue

    print(f"Erreur Gemini : {derniere_erreur}")
    return False, derniere_erreur


def assistant_ia_vue(request):
    """Endpoint AJAX pour l'assistant IA connecté au stock, avec protections anti-spam."""
    if request.method != "POST":
        return JsonResponse({"erreur": "Méthode non autorisée"}, status=405)

    try:
        data = json.loads(request.body)
        message_client = data.get("message", "").strip()
        boutique_slug = data.get("boutique_slug", "").strip()
    except Exception:
        message_client = request.POST.get("message", "").strip()
        boutique_slug = request.POST.get("boutique_slug", "").strip()

    if not message_client:
        return JsonResponse({"reponse": "Écris-moi un petit message !"})

    if len(message_client) > 500:
        return JsonResponse({"reponse": "Ton message est un peu trop long (500 caractères maximum)."})

    client_ip = _get_client_ip(request)
    cache_key = f"rate_limit_ai_{client_ip}"
    requetes_recentes = cache.get(cache_key, 0)

    if requetes_recentes >= 12:
        return JsonResponse({
            "reponse": "Oups ! Tu envoies des messages trop rapidement. Attends une petite minute."
        }, status=429)

    cache.set(cache_key, requetes_recentes + 1, timeout=60)

    profil = ProfilBoutique.objects.filter(slug=boutique_slug).first() or ProfilBoutique.objects.first()
    nom_boutique = profil.nom if profil else "notre boutique"
    secteur_boutique = profil.get_secteur_display() if profil else "Commerce général"
    slug_actuel = profil.slug if profil else "default"

    global_key = "rate_limit_ai_global"
    boutique_key = f"rate_limit_ai_boutique_{slug_actuel}"
    req_global = cache.get(global_key, 0)
    req_boutique = cache.get(boutique_key, 0)
    if req_global >= 120 or req_boutique >= 30:
        return JsonResponse({
            "reponse": "L'assistant est très sollicité en ce moment. Réessayez dans une minute."
        }, status=429)

    cache.set(global_key, req_global + 1, timeout=60)
    cache.set(boutique_key, req_boutique + 1, timeout=60)

    API_KEY = getattr(settings, "GEMINI_API_KEY", "").strip()
    if not API_KEY:
        return JsonResponse({"reponse": "Clé API Gemini non configurée dans settings.py."})

    liste_produits = ""
    if profil:
        produits_dispo = profil.produits.filter(stock__gt=0)
        if produits_dispo.exists():
            lignes = [f"- {p.nom} ({p.get_categorie_display()}) : {p.prix} | {p.caracteristiques}" for p in produits_dispo]
            liste_produits = "\n".join(lignes)
        else:
            liste_produits = "Aucun produit en stock pour le moment."

    cle_session = f"chat_historique_{slug_actuel}"
    historique = request.session.get(cle_session, [])
    historique.append(f"Client : {message_client}")
    historique = historique[-8:]

    prompt_complet = "\n".join(historique)

    instructions_systeme = (
        f"Tu es un conseiller de vente humain, calme et naturel de la boutique '{nom_boutique}' "
        f"(Secteur : {secteur_boutique}).\n"
        f"RÈGLES STRICTES :\n"
        f"- Adapte ton vocabulaire au secteur d'activité de la boutique.\n"
        f"- Ne dis JAMAIS 'Bonjour' ou 'Bienvenue' si la conversation a déjà commencé.\n"
        f"- Fais des réponses courtes et naturelles (2 à 3 phrases maximum), comme sur WhatsApp.\n"
        f"- Propose UNIQUEMENT les articles en stock ci-dessous :\n\n"
        f"STOCK RÉEL DISPONIBLE :\n{liste_produits}"
    )

    succes, resultat = appeler_gemini(instructions_systeme, prompt_complet, API_KEY)

    if succes:
        historique.append(f"Vendeur : {resultat}")
        request.session[cle_session] = historique
        return JsonResponse({"reponse": resultat})

    return JsonResponse({"reponse": "Désolé, je rencontre un petit souci de connexion. Pouvez-vous répéter ?"})


def politique_confidentialite(request):
    return render(request, "boutique/politique_confidentialite.html")


@login_required(login_url="connexion")
@require_POST
def vendeur_config_fb(request):
    profil = _get_profil_vendeur(request.user)
    page_id = (request.POST.get("facebook_page_id") or "").strip()
    token_saisi = (request.POST.get("facebook_page_token") or "").strip()
    effacer_token = request.POST.get("effacer_token") == "1"

    profil.facebook_page_id = page_id or None
    update_fields = ["facebook_page_id"]

    if effacer_token:
        profil.facebook_page_token = None
        update_fields.append("facebook_page_token")
    elif token_saisi:
        try:
            profil.facebook_page_token = chiffrer_token_fb(token_saisi)
        except TokenEncryptionError as exc:
            messages.error(request, str(exc))
            return redirect(f"{reverse('vendeur')}#marketing-facebook")
        update_fields.append("facebook_page_token")

    profil.save(update_fields=update_fields)
    messages.success(request, "Configuration Facebook enregistrée (jeton chiffré).")
    return redirect(f"{reverse('vendeur')}#marketing-facebook")


def _user_can_publish_shop_baby(user) -> bool:
    """Vérifie que l'utilisateur est superuser ou propriétaire d'une boutique Shop Baby."""
    if not user or not user.is_active:
        return False
    if user.is_superuser:
        return True
    return ProfilBoutique.objects.filter(
        user=user,
        nom__iexact="Shop Baby",
    ).exists()


@require_POST
@login_required(login_url="connexion")
def vendeur_shop_baby_test_publish(request):
    """Test unique de publication sur Shop Baby depuis l'espace vendeur."""
    est_ajax = (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("Accept") or "")
    )
    retour = f"{reverse('vendeur')}#marketing-facebook"

    if not _user_can_publish_shop_baby(request.user):
        if est_ajax:
            return JsonResponse({"ok": False, "error": "Accès refusé pour cette boutique."}, status=403)
        messages.error(request, "Accès refusé pour cette boutique.")
        return redirect(retour)

    message = (request.POST.get("message") or "").strip()
    link = (request.POST.get("link") or "").strip()

    if not message and not link:
        if est_ajax:
            return JsonResponse({"ok": False, "error": "Fournis au moins un message ou un lien."}, status=400)
        messages.warning(request, "Fournis au moins un message ou un lien à publier.")
        return redirect(retour)

    try:
        result = publish_shop_baby_post(message=message, link=link)
    except MetaClientError as exc:
        if est_ajax:
            return JsonResponse({"ok": False, "error": str(exc)}, status=502)
        messages.error(request, f"Échec publication Shop Baby : {exc}")
        return redirect(retour)

    if est_ajax:
        return JsonResponse({"ok": True, "result": result})

    post_id = result.get("id") or "OK"
    messages.success(request, f"Publication test Shop Baby réussie (ID : {post_id}).")
    return redirect(retour)


@require_GET
@user_passes_test(lambda u: u.is_active and u.is_superuser, login_url="/admin/login/")
def shop_baby_status(request):
    """Route interne de diagnostic réservée au superutilisateur."""
    try:
        info = get_shop_baby_info()
    except MetaClientError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)

    return JsonResponse(
        {
            "ok": True,
            "id": info.get("id"),
            "name": info.get("name"),
        }
    )


@require_POST
@user_passes_test(lambda u: u.is_active and u.is_superuser, login_url="/admin/login/")
def shop_baby_test_publish(request):
    """Route de test interne (POST) pour publier un message sur Shop Baby."""
    message = (request.POST.get("message") or "").strip()
    link = (request.POST.get("link") or "").strip()

    try:
        result = publish_shop_baby_post(message=message, link=link)
    except MetaClientError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)

    return JsonResponse({"ok": True, "result": result})
