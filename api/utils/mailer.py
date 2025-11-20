# api/utils/mailer.py
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.utils.html import strip_tags

import threading

def _send_with_optional_mailtrap(subject: str, html_content: str, to_email: str) -> bool:
    """
    Envoie un email via le SMTP principal (settings.* EMAIL_*), puis, si
    MAILTRAP_ENABLED=True, en envoie aussi une copie via Mailtrap.
    Retourne True si au moins un des deux envois a réussi.
    """
    text_content = strip_tags(html_content)
    sent_primary = False
    sent_mailtrap = False

    # 1) SMTP principal (backend par défaut configuré dans settings)
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_content,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@medflow.tn"),
            to=[to_email],
        )
        msg.attach_alternative(html_content, "text/html")
        msg.send(fail_silently=False)
        sent_primary = True
    except Exception:
        pass

    # 2) Copie Mailtrap si activé
    if getattr(settings, "MAILTRAP_ENABLED", False):
        try:
            conn = get_connection(
                backend="django.core.mail.backends.smtp.EmailBackend",
                host=getattr(settings, "MAILTRAP_HOST", None),
                port=getattr(settings, "MAILTRAP_PORT", None),
                username=getattr(settings, "MAILTRAP_USER", None),
                password=getattr(settings, "MAILTRAP_PASSWORD", None),
                use_tls=True,
                timeout=getattr(settings, "EMAIL_TIMEOUT", 20),
            )
            msg2 = EmailMultiAlternatives(
                subject=subject,
                body=text_content,
                from_email=getattr(settings, "MAILTRAP_FROM_EMAIL",
                                   getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@medflow.tn")),
                to=[to_email],  # tu peux mettre une adresse de test si tu préfères
                connection=conn,
            )
            msg2.attach_alternative(html_content, "text/html")
            msg2.send(fail_silently=False)
            sent_mailtrap = True
        except Exception:
            pass

    return bool(sent_primary or sent_mailtrap)
def _run_async_email(func, *args, **kwargs) -> bool:
    """
    Lance l'envoi d'email dans un thread séparé.
    - Retourne True si le thread a bien été démarré.
    - On ignore les exceptions dans le thread pour ne pas casser l'API.

    ⚠️ Important :
    Ce bool ne veut plus dire "email bien arrivé", mais "tâche d'envoi lancée".
    """
    def _target():
        try:
            func(*args, **kwargs)
        except Exception:
            # Ici tu peux ajouter un logging si tu veux débugger les emails
            # import logging; logging.getLogger(__name__).exception("Erreur envoi email async")
            pass

    try:
        t = threading.Thread(target=_target, daemon=True)
        t.start()
        return True
    except Exception:
        return False


def _send_welcome_email(to_email: str, full_name: str, clinic_name: str,
                                                login_url: str, temp_password: str, role_label: str) -> bool:
        """
        Modèle d'email 'Bienvenue' avec mot de passe provisoire.
        Utilisé pour admin, médecin, réceptionniste, patient.
        """
        subject = f"[MedFlow] Accès {role_label} – {clinic_name}"
        # HTML plus soigné, compatible clients mail (styles inline)
        html_content = f"""
<div style="font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:#222;">
    <!-- Preview text (hidden) -->
    <span style="display:none;visibility:hidden;mso-hide:all;font-size:1px;line-height:1px;">Votre compte {role_label} pour {clinic_name} a été créé — retrouvez vos identifiants ci-dessous.</span>
    <table width="100%" cellpadding="0" cellspacing="0" role="presentation">
        <tr>
            <td align="center" style="padding:20px 10px; background:#f4f6f8;">
                <table width="600" cellpadding="0" cellspacing="0" role="presentation" style="max-width:600px;background:#ffffff;border-radius:8px;overflow:hidden;">
                    <tr>
                        <td style="background:linear-gradient(90deg,#2F8FED 0%, #1BA39C 100%); padding:18px 24px; color:#fff;">
                            <h1 style="margin:0;font-size:20px;font-weight:600;">MedFlow</h1>
                        </td>
                    </tr>
                    <tr>
                        <td style="padding:24px;">
                            <h2 style="margin:0 0 12px 0;font-size:18px;color:#0b3a66;">Bienvenue, {full_name} 👋</h2>
                            <p style="margin:0 0 16px 0;">Votre compte <strong>{role_label}</strong> pour la clinique <strong>{clinic_name}</strong> a bien été créé.</p>

                            <table cellpadding="0" cellspacing="0" role="presentation" style="width:100%;margin:16px 0;padding:12px;background:#f7fbff;border:1px solid #e6f0fb;border-radius:6px;">
                                <tr>
                                    <td style="font-size:14px;color:#0b3a66;padding-bottom:8px;"><strong>Connexion</strong></td>
                                </tr>
                                <tr>
                                    <td style="font-size:14px;color:#333;">
                                        <a href="{login_url}" style="color:#1a73e8;text-decoration:none;display:inline-block;word-break:break-all;">{login_url}</a>
                                    </td>
                                </tr>
                                <tr>
                                    <td style="padding-top:8px;font-size:14px;color:#333;">
                                        <div><strong>Email&nbsp;:</strong> {to_email}</div>
                                        <div style="margin-top:6px;"><strong>Mot de passe provisoire&nbsp;:</strong> <span style="background:#fff;border:1px solid #e1e8ef;padding:4px 8px;border-radius:4px;font-family:monospace;">{temp_password}</span></div>
                                    </td>
                                </tr>
                            </table>

                            <p style="margin:0 0 16px 0;color:#b00;"><em>Pensez à changer votre mot de passe après la première connexion.</em></p>

                            <p style="margin:0 0 18px 0;">
                                <a href="{login_url}" style="display:inline-block;background:#2F8FED;color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none;font-weight:600;">Se connecter</a>
                            </p>

                            <hr style="border:none;border-top:1px solid #eef3f8;margin:18px 0;"/>
                            <p style="margin:0;font-size:13px;color:#666;">Merci d'utiliser <strong>MedFlow</strong> — votre plateforme de gestion de clinique.</p>
                        </td>
                    </tr>
                    <tr>
                        <td style="background:#fbfdff;padding:12px 16px;color:#9aa7b2;font-size:12px;text-align:center;">
                            <div>Si vous n'avez pas demandé ce compte, ignorez cet e-mail ou contactez le support.</div>
                        </td>
                    </tr>
                </table>
            </td>
        </tr>
    </table>
</div>
"""
        return _send_with_optional_mailtrap(subject, html_content, to_email)


# === Raccourcis par rôle (avec mot de passe provisoire) ===
def send_doctor_welcome_email(email, name, clinic_name, login_url, temp_password) -> bool:
  
    return _run_async_email(_send_welcome_email, email, name, clinic_name, login_url, temp_password, "médecin")

def send_receptionist_welcome_email(email, name, clinic_name, login_url, temp_password) -> bool:
    return _run_async_email(_send_welcome_email, email, name, clinic_name, login_url, temp_password, "réceptionniste")

def send_patient_welcome_email(email, name, clinic_name, login_url, temp_password) -> bool:
    return _run_async_email(_send_welcome_email, email, name, clinic_name, login_url, temp_password, "patient")

def send_admin_welcome_email(admin_email, admin_name, clinic_name, login_url, temp_password) -> bool:
    return _run_async_email(_send_welcome_email, admin_email, admin_name, clinic_name, login_url, temp_password,
                               "administrateur de clinique")


# === Nouveau : cas où l'admin existait déjà (mot de passe inchangé) ===
def send_admin_existing_account_email(admin_email: str, admin_name: str, clinic_name: str, login_url: str) -> bool:
        """
        L'utilisateur admin existait déjà : on confirme le rattachement à la clinique,
        sans donner de mot de passe (il reste inchangé).
        """
        subject = f"[MedFlow] Rattachement administrateur – {clinic_name}"
        html = f"""
<div style="font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:#222;">
    <span style="display:none;visibility:hidden;mso-hide:all;font-size:1px;line-height:1px;">Votre compte administrateur a été rattaché à {clinic_name}.</span>
    <table width="100%" cellpadding="0" cellspacing="0" role="presentation">
        <tr>
            <td align="center" style="padding:20px 10px; background:#f4f6f8;">
                <table width="600" cellpadding="0" cellspacing="0" role="presentation" style="max-width:600px;background:#ffffff;border-radius:8px;overflow:hidden;">
                    <tr>
                        <td style="background:linear-gradient(90deg,#2F8FED 0%, #1BA39C 100%); padding:14px 18px; color:#fff;">
                            <strong>MedFlow</strong>
                        </td>
                    </tr>
                    <tr>
                        <td style="padding:18px;">
                            <h2 style="margin:0 0 10px 0;font-size:16px;color:#0b3a66;">Rattachement confirmé</h2>
                            <p style="margin:0 0 12px 0;">Bonjour <strong>{admin_name}</strong>,</p>
                            <p style="margin:0 0 14px 0;">Votre compte <strong>administrateur</strong> a été rattaché à la clinique <strong>{clinic_name}</strong>.</p>
                            <p style="margin:0 0 16px 0;"><strong>Connexion :</strong> <a href="{login_url}" style="color:#1a73e8;text-decoration:none;">{login_url}</a></p>
                            <p style="margin:0 0 8px 0;"><strong>Email :</strong> {admin_email}</p>
                            <p style="margin:0 0 18px 0;"><strong>Mot de passe :</strong> inchangé (utilisez celui que vous utilisez déjà).</p>
                            <hr style="border:none;border-top:1px solid #eef3f8;margin:18px 0;"/>
                            <p style="margin:0;font-size:13px;color:#666;">Merci d'utiliser <strong>MedFlow</strong>.</p>
                        </td>
                    </tr>
                </table>
            </td>
        </tr>
    </table>
</div>
"""
        return _run_async_email(_send_with_optional_mailtrap, subject, html, admin_email)


def send_password_reset_code(email: str, code: str, login_url: str) -> bool:
    subject = "[MedFlow] Code de réinitialisation de mot de passe"
    html = f"""
    <div style="font-family:Arial,sans-serif">
      <h2>Réinitialisation du mot de passe</h2>
      <p>Bonjour,</p>
      <p>Vous (ou quelqu'un) a demandé la réinitialisation du mot de passe pour votre compte.</p>
      <p><b>Code de vérification</b> : <span style="font-size:20px;">{code}</span></p>
      <p>Ce code expire dans {int(getattr(settings, 'PASSWORD_RESET_TTL_SECONDS', 900)/60)} minutes.</p>
      <p>Si vous n'avez pas demandé cette opération, ignorez cet email.</p>
      <p>Se connecter : <a href="{login_url}">{login_url}</a></p>
      <hr/>
      <p>Merci,<br/>L'équipe MedFlow</p>
    </div>
    """
    return _run_async_email(_send_with_optional_mailtrap, subject, html, email)

def send_admin_forced_password_email(
    to_email: str,
    full_name: str,
    new_password: str,
    changed_by: str,
    login_url: str,
    clinic_name: str = None,
) -> bool:
    """
    Envoie (en asynchrone) un email indiquant qu'un administrateur a forcé
    la réinitialisation du mot de passe de l'utilisateur.

    ⚠️ Le booléen retourné signifie seulement :
       - True  => la tâche d'envoi asynchrone a bien été lancée
       - False => erreur lors du démarrage du thread
    """
    subject = "[MedFlow] Votre mot de passe a été réinitialisé"

    clinic_info = f" pour la clinique <strong>{clinic_name}</strong>" if clinic_name else ""

    html_content = f"""
    <div style="font-family:Arial,sans-serif">
      <h2>Mot de passe mis à jour</h2>
      <p>Bonjour <strong>{full_name}</strong>,</p>
      <p>
        Votre mot de passe{clinic_info} a été modifié par l’administrateur
        <strong>{changed_by}</strong>.
      </p>
      <p>
        <b>Nouveau mot de passe :</b> {new_password}<br/>
        <b>Email :</b> {to_email}<br/>
        <b>Connexion :</b> <a href="{login_url}">{login_url}</a>
      </p>
      <p style="color:#b00">Pour des raisons de sécurité, changez-le immédiatement après votre connexion.</p>
      <hr/>
      <p>Merci d'utiliser MedFlow.</p>
    </div>
    """

    # Envoi asynchrone via le pipeline central (SMTP principal + Mailtrap éventuel)
    return _run_async_email(_send_with_optional_mailtrap, subject, html_content, to_email)

def send_consultation_request_approved_email(*, patient, doctor, clinic, date, start, end) -> bool:
    """
    Notifie le patient qu'une demande de consultation a été approuvée.
    Utilise le pipeline central `_send_with_optional_mailtrap`.
    """
    subject = f"[{clinic.name}] Votre consultation est planifiée"

    # HTML (avec styles inline pour compatibilité clients mail)
    html = f"""
<div style="font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:#222;">
  <span style="display:none;visibility:hidden;mso-hide:all;font-size:1px;line-height:1px;">
    Votre demande a été approuvée – détails du rendez-vous.
  </span>
  <table width="100%" cellpadding="0" cellspacing="0" role="presentation">
    <tr>
      <td align="center" style="padding:20px 10px; background:#f4f6f8;">
        <table width="600" cellpadding="0" cellspacing="0" role="presentation" style="max-width:600px;background:#ffffff;border-radius:8px;overflow:hidden;">
          <tr>
            <td style="background:linear-gradient(90deg,#2F8FED 0%, #1BA39C 100%); padding:16px 22px; color:#fff;">
              <strong>MedFlow</strong>
            </td>
          </tr>
          <tr>
            <td style="padding:22px;">
              <h2 style="margin:0 0 12px 0;font-size:18px;color:#0b3a66;">Confirmation de rendez-vous ✅</h2>
              <p style="margin:0 0 10px 0;">Bonjour <strong>{getattr(patient.user,'full_name','')}</strong>,</p>
              <p style="margin:0 0 16px 0;">
                Votre demande de consultation a été <strong>approuvée</strong>.
              </p>
              <table cellpadding="0" cellspacing="0" role="presentation" style="width:100%;margin:10px 0 16px 0;padding:12px;background:#f7fbff;border:1px solid #e6f0fb;border-radius:6px;">
                <tr><td style="font-size:14px;color:#0b3a66;padding-bottom:6px;"><strong>Détails</strong></td></tr>
                <tr><td style="font-size:14px;color:#333;">Médecin : <strong>{getattr(doctor.user,'full_name','')}</strong></td></tr>
                <tr><td style="font-size:14px;color:#333;">Clinique : <strong>{clinic.name}</strong></td></tr>
                <tr><td style="font-size:14px;color:#333;">Date : <strong>{date}</strong></td></tr>
                <tr><td style="font-size:14px;color:#333;">Heure : <strong>{start} – {end}</strong></td></tr>
              </table>
              <p style="margin:0 0 16px 0;">Merci de vous présenter quelques minutes en avance.</p>
              <hr style="border:none;border-top:1px solid #eef3f8;margin:18px 0;"/>
              <p style="margin:0;font-size:13px;color:#666;">À bientôt, l'équipe <strong>MedFlow</strong>.</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</div>
"""
    return _run_async_email(_send_with_optional_mailtrap, subject, html, getattr(patient.user, "email", ""))


def send_consultation_request_rejected_email(*, patient, doctor, clinic, note: str = "") -> bool:
    """
    Notifie le patient qu'une demande de consultation a été rejetée
    (avec motif optionnel). Utilise le pipeline `_send_with_optional_mailtrap`.
    """
    subject = f"[{clinic.name}] Votre demande de consultation"

    html = f"""
<div style="font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:#222;">
  <span style="display:none;visibility:hidden;mso-hide:all;font-size:1px;line-height:1px;">
    Votre demande a été rejetée – vous pouvez proposer d'autres disponibilités.
  </span>
  <table width="100%" cellpadding="0" cellspacing="0" role="presentation">
    <tr>
      <td align="center" style="padding:20px 10px; background:#f4f6f8;">
        <table width="600" cellpadding="0" cellspacing="0" role="presentation" style="max-width:600px;background:#ffffff;border-radius:8px;overflow:hidden;">
          <tr>
            <td style="background:#b42318; padding:16px 22px; color:#fff;">
              <strong>MedFlow</strong>
            </td>
          </tr>
          <tr>
            <td style="padding:22px;">
              <h2 style="margin:0 0 12px 0;font-size:18px;color:#0b3a66;">Demande non retenue</h2>
              <p style="margin:0 0 10px 0;">Bonjour <strong>{getattr(patient.user,'full_name','')}</strong>,</p>
              <p style="margin:0 0 14px 0;">
                Votre demande de consultation auprès de <strong>{getattr(doctor.user,'full_name','')}</strong> à la clinique <strong>{clinic.name}</strong> n'a pas pu être acceptée.
              </p>
              <p style="margin:0 0 14px 0;"><strong>Motif :</strong> {note or "—"}</p>
              <p style="margin:0 0 16px 0;">Vous pouvez soumettre d'autres disponibilités depuis votre espace.</p>
              <hr style="border:none;border-top:1px solid #eef3f8;margin:18px 0;"/>
              <p style="margin:0;font-size:13px;color:#666;">Merci de votre compréhension, l'équipe <strong>MedFlow</strong>.</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</div>
"""
    return _run_async_email(_send_with_optional_mailtrap, subject, html, getattr(patient.user, "email", ""))
