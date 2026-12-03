# Temporal FFT

Филтър по времето за всеки пиксел и всеки цвят. Бързото движение, бавното, една честотна лента или самият спектър.

Има версия за телефон и версия за Windows. Клипът и мястото на записа се избират от прозорец.

## Телефон

Свали **Temporal-FFT-1.9.apk** от [Releases](https://github.com/smouky577/temporal-fft/releases) и го инсталирай. Ако Android попита, разреши инсталация от този файл.

Кодът за телефона е в папката `android`.

Телефонът смалява клипа до 480 px и обработва първите 10 секунди като едно цяло, без да ги реже по време. Кадрите се пазят временно във файл на телефона, затова трябва малко свободно място. Долу пише колко секунди реално са влезли.

## Windows

Свали **Temporal-FFT-Windows-1.9.zip** от [Releases](https://github.com/smouky577/temporal-fft/releases). Цъкни върху името на zip файла. Той се сваля цял.

Не отваряй `temporal_app.py` и `temporal.py` в сайта и не копирай текста в нов файл. Така файловете само се показват, не се свалят.

Разархивирай zip-а. В папката има:

- `Temporal FFT.bat` — пуска програмата
- `temporal_app.py` — прозорецът
- `temporal.py` — самият филтър

Кликни два пъти върху `Temporal FFT.bat`. Трите файла трябва да останат в една папка.

Батникът стартира `C:\Python314\pythonw.exe` с `temporal_app.py`. В този Python вече са нужните библиотеки: OpenCV, NumPy и Pillow.

Ако прозорецът не се появи, отвори папката в командния ред и пусни:

```bat
C:\Python314\python.exe temporal_app.py
```

Така на екрана се вижда какво липсва.

## Режими

Всеки пиксел се гледа във времето: колко бързо се мени цветът му. Скоростта се мери в херцове (Hz). 1 Hz е веднъж в секунда, 10 Hz са десет пъти в секунда. Най-бързото, което клипът може да покаже, е половината от кадрите му в секунда: при 30 fps това са 15 Hz, при 240 fps са 120 Hz.

- **Бързи** — усилва това, което се мени по-бързо от **Граница**: трептене, вибрация, бързо движение. Ако **Цветове** и **Черно-бяло** са изключени, по-бавното изчезва и бързото се рисува върху сиво. Ако едното е включено, картината остава и усиленото се добавя върху нея. **Усилване** прави бързото по-силно. Пример: вибрация на машина или струна. Внимание: при снимане на 240 fps на лампи се вижда и тяхното премигване (100 Hz).
- **Бавни** — обратното на Бързи. Остава само това, което се мени по-бавно от **Граница**. Бързото движение и шумът се размазват и изчезват, цветовете са истинските. Пример: сянка или светлина, която се мести бавно през деня.
- **Лента** — като Бързи, но усилва само скоростите между долната и горната граница. Останалото изчезва само на сивия изглед. На телефона двете граници са един плъзгач **Честоти** с две топчета, на Windows са **Долна** и **Горна**. Пример: дишане е около 0,2–0,5 Hz, пулсът е около 1–2 Hz.
- **Спектър** — не показва движението, а колко силна е всяка скорост. Всеки кадър е една скорост: първите кадри са бавните, последните са бързите. Светло място значи, че там има силно движение с тази скорост. Границите избират кои скорости влизат, а усилването прави слабите по-светли. Черното е средната сила и всичко под нея, бялото е най-силната. Спектърът се записва с 10 кадъра в секунда, за да се вижда всяка честота.

На Windows бутонът **Размер** показва ширината и времето в секунди. Височината се смята сама от ширината, за да не се изкриви картината. По подразбиране са 480 px и 10 секунди. **Оригинал** и **Цял клип** махат тези граници. Ако оригиналът не се събира в паметта, клипът се минава на парчета и се сглобява в един файл.

**Черно-бяло** и **Цветове** се включват поотделно. Ако и двата са изключени, движението се рисува върху сиво.

Звукът не се пренася.

---

# Temporal FFT (English)

A time filter for every pixel and every color channel. Fast motion, slow motion, one frequency band, or the spectrum itself.

There is a phone app and a Windows app. The clip and the save location are chosen in the window.

## Phone

Download **Temporal-FFT-1.9.apk** from [Releases](https://github.com/smouky577/temporal-fft/releases) and install it. Allow installation from this file if Android asks.

The phone source is in the `android` folder.

The phone scales the clip to 480 px and processes the first 10 seconds as one piece, without cutting them in time. The frames are kept in a temporary file on the phone, so it needs a little free storage. The line at the bottom shows how many seconds actually went in.

## Windows

Download **Temporal-FFT-Windows-1.9.zip** from [Releases](https://github.com/smouky577/temporal-fft/releases). Click the zip file name. The whole archive downloads.

Do not open `temporal_app.py` or `temporal.py` on the site and do not paste them into a new file. That only shows the text.

Unzip the archive. The folder contains:

- `Temporal FFT.bat` — starts the program
- `temporal_app.py` — the window
- `temporal.py` — the filter

Double-click `Temporal FFT.bat`. Keep the three files in the same folder.

The batch file starts `C:\Python314\pythonw.exe` with `temporal_app.py`. That Python already has OpenCV, NumPy, and Pillow.

If the window does not open, open the folder in a command prompt and run:

```bat
C:\Python314\python.exe temporal_app.py
```

Any missing library is printed there.

## Modes

Every pixel is followed through time: how fast its color changes. Speed is measured in hertz (Hz). 1 Hz is once a second, 10 Hz is ten times a second. The fastest a clip can show is half its frames per second: 15 Hz at 30 fps, 120 Hz at 240 fps.

- **Fast** — amplifies what changes faster than the **Cutoff**: flicker, vibration, quick motion. With **Colors** and **Black and white** both off, the slower part disappears and the fast part is drawn on gray. With either one on, the picture stays and the amplified part is added to it. **Gain** makes the fast part stronger. Example: a vibrating machine or string. Note: at 240 fps under lamps you also see their flicker (100 Hz).
- **Slow** — the opposite of Fast. Only what changes slower than the **Cutoff** stays. Quick motion and noise blur away, and the colors are the real ones. Example: a shadow or light that moves slowly.
- **Band** — like Fast, but it amplifies only the speeds between the low and high limits. The rest disappears only in the gray view. On the phone both limits are one **Range** slider with two thumbs. On Windows they are **Low** and **High**. Example: breathing is about 0.2–0.5 Hz, a pulse about 1–2 Hz.
- **Spectrum** — shows how strong each speed is instead of the motion itself. Every frame is one speed: the first frames are the slow ones, the last are the fast ones. A bright spot means strong motion at that speed there. The limits choose which speeds appear, and gain makes the weak ones brighter. Black is the average strength and everything below it, white is the strongest. The spectrum is saved at 10 frames per second so every frequency can be seen.

On Windows the **Size** button shows the width and the duration in seconds. The height follows the width, so the picture keeps its shape. The defaults are 480 px and 10 seconds. **Original size** and **Whole clip** remove those limits. If the original clip does not fit in memory, it is processed in pieces and joined into one file.

**Black and white** and **Colors** turn on separately. With both off, the motion is drawn on gray.

Audio is not copied.
