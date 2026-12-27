import os

# Nonaktifkan guard ketat (wajib IGN, email terverifikasi, batas 1 tim/game, kuota 3 turnamen)
# untuk tes-tes legacy yang menguji alur bracket/match dasar secara ringkas.
# Aplikasi produksi (uvicorn / create_app()) tetap default strict_guards=True.
# Tes khusus anti-abuse (test_anti_abuse.py) menyalakan strict_guards=True secara eksplisit.
os.environ.setdefault("BATTLEHUB_STRICT_GUARDS", "false")

# Pastikan pytest tidak pernah mengirim email nyata lewat SMTP Gmail dari file .env lokal.
os.environ["SMTP_HOST"] = ""
os.environ["EMAIL_VERIFICATION_RETURN_DEV_CODE"] = "true"
