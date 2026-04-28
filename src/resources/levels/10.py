import time
from PIL import Image, ImageDraw

# Замеряем начальное время
start_time = time.time()

background_img = Image.open('/home/andr4yka/Desktop/PyCharm/steam-bot/src/resources/background.png')

# Размеры изображения
width, height = 32, 320

# Создаем новое изображение с прозрачным фоном
image = Image.new('RGBA', (width, height), (0, 0, 0, 0))

# Определяем цвета границ для кругов
colors = [
    '#9b9b9b', '#c02942', '#d95b43', '#fecc23', '#467a3c',
    '#4e8ddb', '#7652c9', '#c252c9', '#542437', '#997c52'
]

# Создаем объект для рисования на изображении
draw = ImageDraw.Draw(image)

# Рисуем 10 кругов
for i, color in enumerate(colors):
    top = i * 32
    left = 2
    right = left + 28
    bottom = top + 28

    # Рисуем круг
    draw.ellipse([left, top, right, bottom], outline=color, width=2)

# Сохраняем изображение
image.save('/home/andr4yka/Desktop/PyCharm/steam-bot/src/resources/levels/hollow_circles.png')

# Замеряем конечное время
end_time = time.time()

# Выводим время выполнения
execution_time = end_time - start_time
print(f"Время выполнения: {execution_time:.4f} секунд")
