# Налаштування під конкретного клієнта. Для нового замовника міняєш тільки цей файл.

BUSINESS_NAME = "Barber Demo"
ADDRESS = "м. Київ, вул. Хрещатик, 1"
PHONE = "+380 00 000 00 00"
INSTAGRAM = "https://instagram.com/barber_demo"
MAPS_URL = "https://maps.google.com/?q=Хрещатик+1+Київ"

# Послуги: код -> (назва, ціна в грн, тривалість у хв)
SERVICES = {
    "haircut": ("Чоловіча стрижка", 450, 60),
    "beard": ("Оформлення бороди", 300, 30),
    "combo": ("Стрижка + борода", 650, 90),
    "kids": ("Дитяча стрижка", 350, 45),
}

# Робочі години та дні (0 = понеділок ... 6 = неділя)
WORK_START_HOUR = 10
WORK_END_HOUR = 20
DAYS_OFF = {6}
DAYS_AHEAD = 7
