from datetime import timedelta
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone
from .models import CodeVerification


def envoyer_otp_inscription(user, email, duree_minutes=10):
    # Au maximum 5 codes par heure
    depuis = timezone.now() - timedelta(hours=1)
    if CodeVerification.objects.filter(utilisateur=user, cree_le__gte=depuis).count() >= 5:
        raise ValueError("Trop de codes demandÃ©s. RÃ©essayez plus tard.")

    # Invalide les anciens codes non utilisÃ©s
    CodeVerification.objects.filter(utilisateur=user, utilise=False).update(utilise=True)

    code_clair = CodeVerification.generer_code()
    maintenant = timezone.now()

    otp = CodeVerification.objects.create(
        utilisateur=user,
        email=email,
        code_hash=CodeVerification.hasher_code(code_clair),
        expire_le=maintenant + timedelta(minutes=duree_minutes),
        dernier_envoi_le=maintenant,
    )

    sujet = "Votre code de vÃ©rification â€” Inscription boutique"
    message = (
        f"Bonjour {user.username},\n\n"
        f"Voici votre code de vÃ©rification Ã  6 chiffres : {code_clair}\n"
        f"Il expire dans {duree_minutes} minutes.\n\n"
        f"Si vous n'Ãªtes pas Ã  l'origine de cette demande, ignorez cet e-mail."
    )
    expediteur = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@example.com")

    send_mail(
        subject=sujet,
        message=message,
        from_email=expediteur,
        recipient_list=[email],
        fail_silently=False,
    )
    return otp