# Temporal FFT

Филтър по времето за всеки пиксел и всеки цвят. Бързото движение, бавното, една честотна лента или самият спектър.

Има версия за телефон и версия за Windows. Клипът и мястото на записа се избират от прозорец.

## Телефон

Свали **Temporal-FFT-2.2.apk** от [Releases](https://github.com/smouky577/temporal-fft/releases) и го инсталирай. Ако Android попита, разреши инсталация от този файл.

Кодът за телефона е в папката `android`.

Телефонът смалява клипа до 480 px и обработва началото му като едно цяло, без да го реже по време. Колко секунди:

- **Бързи** и **Спектър**: 10 секунди.
- **Бавни**: плъзгачът **Време**, от 5 до 30 секунди. Клип с 60 кадъра в секунда се чете с 30, защото за бавните промени стигат.
- **Лента**: 5 цикъла на долната граница, поне 10 и най-много 30 секунди. Пример: 0,5 Hz → 10 сек, 0,2 Hz → 25 сек, под 0,17 Hz → 30 сек.

Кадрите се пазят временно във файл на телефона: около 0,8 GB за 30 секунди при 30 кадъра в секунда. Ако мястото не стига, приложението взима толкова секунди, колкото се събират. Долу пише колко секунди реално са влезли. Когато още няма резултат, на черния екран пише кратко обяснение на режимите.

Долу вдясно на черния екран има малък QR код с пълно обяснение на бутоните, режимите и плъзгачите. Цъкни го и той става голям. Цъкни още веднъж и се записва като снимка в `Pictures/Temporal FFT`, за да го прочетеш с друг телефон. Ако в GitHub има по-нова версия, долу вляво се показва стрелка нагоре с номера ѝ. Цъкни я и се отваря страницата за сваляне.

## Windows

Най-лесно: свали **Temporal-FFT-2.2.exe** от [Release 2.2](https://github.com/smouky577/temporal-fft/releases/tag/v2.2) и го пусни с двоен клик. Не трябва Python и нищо не се инсталира, а звукът също работи. Файлът е около 115 MB и тръгва за няколко секунди, защото първо се разархивира. Ако Windows покаже „Windows protected your PC“, натисни „More info“ → „Run anyway“.

Друг начин, ако имаш Python: свали **Temporal-FFT-Windows-2.2.zip** от [Release 2.2](https://github.com/smouky577/temporal-fft/releases/tag/v2.2). Цъкни върху името на zip файла. Той се сваля цял.

Не отваряй `temporal_app.py` и `temporal.py` в сайта и не копирай текста в нов файл. Така файловете само се показват, не се свалят.

Разархивирай zip-а. В папката има:

- `Temporal FFT.bat` — пуска програмата
- `temporal_app.py` — прозорецът
- `temporal.py` — самият филтър

Кликни два пъти върху `Temporal FFT.bat`. Трите файла трябва да останат в една папка.

Батникът търси Python в този ред: `C:\Python314\pythonw.exe`, после `pyw -3`, после `pythonw`. Ако нямаш Python, свали го от python.org и пусни веднъж:

```bat
py -3 -m pip install opencv-python numpy pillow imageio-ffmpeg segno
```

`imageio-ffmpeg` е нужен само за звука. Без него програмата работи, но видеото е без звук. `segno` е само за QR кода с помощ. Без него няма QR.

Ако прозорецът не се появи, отвори папката в командния ред и пусни:

```bat
C:\Python314\python.exe temporal_app.py
```

Така на екрана се вижда какво липсва.

## Режими

Всеки пиксел се гледа във времето: колко бързо се мени цветът му. Скоростта се мери в херцове (Hz). 1 Hz е веднъж в секунда, 10 Hz са десет пъти в секунда. Най-бързото, което клипът може да покаже, е половината от кадрите му в секунда: при 30 fps това са 15 Hz, при 240 fps са 120 Hz.

- **Бързи** — усилва това, което се мени по-бързо от **Граница**: трептене, вибрация, бързо движение. Ако **Цветове** и **Черно-бяло** са изключени, по-бавното изчезва и бързото се рисува върху сиво. Ако едното е включено, картината остава и усиленото се добавя върху нея. **Усилване** прави бързото по-силно. Пример: вибрация на машина или струна. Внимание: при снимане на 240 fps на лампи се вижда и тяхното премигване (100 Hz).
- **Бавни** — обратното на Бързи. Остава само това, което се мени по-бавно от **Граница**. Бързото движение и шумът се размазват и изчезват. С **Цветове** или **Черно-бяло** се вижда самата картина. Ако и двата са изключени, неподвижният фон става сив и остава само това, което бавно се мести, усилено с **Усилване** (1–20×). Тогава плъзгачът **Усилване** е на мястото на **Време**. Промяната, която е еднаква за целия кадър, се маха. Така камерата не оцветява картината, когато сама си сменя яркостта и баланса на бялото. По същата причина обаче изчезва и светлина, която се сменя навсякъде еднакво. Голямо усилване (10× и нагоре) е за много слаби промени: люлеене на сграда или дърво, огъване под товар, дишане. Тогава телефонът трябва да е на стойка, иначе се усилва и треперенето на ръката. Пример: сянка или светлина, която се мести бавно през деня.
- **Лента** — като Бързи, но усилва само скоростите между долната и горната граница. Останалото изчезва само на сивия изглед. На телефона двете граници са един плъзгач **Честоти** с две топчета, на Windows са **Долна** и **Горна**. Пример: дишане е около 0,2–0,5 Hz, пулсът е около 1–2 Hz.
- **Спектър** — не показва движението, а колко силна е всяка скорост. Всеки кадър е една скорост: първите кадри са бавните, последните са бързите. Светло място значи, че там има силно движение с тази скорост. Границите избират кои скорости влизат, а усилването прави слабите по-светли. Черното е средната сила и всичко под нея, бялото е най-силната. Спектърът се записва с 10 кадъра в секунда, за да се вижда всяка честота.

На Windows бутонът **Размер** показва ширината и времето в секунди. Височината се смята сама от ширината, за да не се изкриви картината. По подразбиране са 480 px и 10 секунди. **Оригинал** и **Цял клип** махат тези граници. Ако оригиналът не се събира в паметта, клипът се минава на парчета и се сглобява в един файл.

**Черно-бяло** и **Цветове** се включват поотделно. Ако и двата са изключени, движението се рисува върху сиво.

Звук: при Бързи, Бавни и Лента звукът се копира от оригинала, защото кадрите и скоростта остават същите. На Windows за това трябва ffmpeg (от `imageio-ffmpeg`, от PATH или `ffmpeg.exe` до програмата). Спектърът е без звук, защото там кадрите са честоти, а не моменти от времето. Прегледът пуска звука и на телефона, и на Windows.

Докато няма отворен клип, долу вдясно има малък QR код с пълно обяснение на бутоните, режимите и плъзгачите (на езика от знаменцето). Цъкни го и става голям, за да го снимаш с телефона. Ако в GitHub има по-нова версия, долу вляво се показва стрелка нагоре с номера ѝ. Цъкни я и се отваря страницата за сваляне.

---

# Temporal FFT (English)

A time filter for every pixel and every color channel. Fast motion, slow motion, one frequency band, or the spectrum itself.

There is a phone app and a Windows app. The clip and the save location are chosen in the window.

## Phone

Download **Temporal-FFT-2.2.apk** from [Releases](https://github.com/smouky577/temporal-fft/releases) and install it. Allow installation from this file if Android asks.

The phone source is in the `android` folder.

The phone scales the clip to 480 px and processes its start as one piece, without cutting it in time. How many seconds:

- **Fast** and **Spectrum**: 10 seconds.
- **Slow**: the **Time** slider, from 5 to 30 seconds. A clip with 60 frames per second is read at 30, because that is enough for slow changes.
- **Band**: 5 cycles of the lower limit, at least 10 and at most 30 seconds. Example: 0.5 Hz → 10 sec, 0.2 Hz → 25 sec, below 0.17 Hz → 30 sec.

The frames are kept in a temporary file on the phone: about 0.8 GB for 30 seconds at 30 frames per second. If there is not enough room, the app takes as many seconds as fit. The line at the bottom shows how many seconds actually went in. Before there is a result, the black screen shows a short explanation of the modes.

At the bottom right of the black screen there is a small QR code with a full guide to the buttons, modes and sliders. Tap it and it gets big. Tap it again and it is saved as a picture in `Pictures/Temporal FFT`, so you can read it with another phone. If GitHub has a newer version, an up arrow with its number shows at the bottom left. Tap it to open the download page.

## Windows

Easiest: download **Temporal-FFT-2.2.exe** from [Release 2.2](https://github.com/smouky577/temporal-fft/releases/tag/v2.2) and double-click it. No Python is needed, nothing is installed, and the sound works too. The file is about 115 MB and takes a few seconds to start, because it unpacks itself first. If Windows shows "Windows protected your PC", click "More info" → "Run anyway".

Another way, if you have Python: download **Temporal-FFT-Windows-2.2.zip** from [Release 2.2](https://github.com/smouky577/temporal-fft/releases/tag/v2.2). Click the zip file name. The whole archive downloads.

Do not open `temporal_app.py` or `temporal.py` on the site and do not paste them into a new file. That only shows the text.

Unzip the archive. The folder contains:

- `Temporal FFT.bat` — starts the program
- `temporal_app.py` — the window
- `temporal.py` — the filter

Double-click `Temporal FFT.bat`. Keep the three files in the same folder.

The batch file looks for Python in this order: `C:\Python314\pythonw.exe`, then `pyw -3`, then `pythonw`. If you do not have Python, get it from python.org and run once:

```bat
py -3 -m pip install opencv-python numpy pillow imageio-ffmpeg segno
```

`imageio-ffmpeg` is only needed for the sound. Without it the program works, but the video has no sound. `segno` is only for the help QR code. Without it there is no QR.

If the window does not open, open the folder in a command prompt and run:

```bat
C:\Python314\python.exe temporal_app.py
```

Any missing library is printed there.

## Modes

Every pixel is followed through time: how fast its color changes. Speed is measured in hertz (Hz). 1 Hz is once a second, 10 Hz is ten times a second. The fastest a clip can show is half its frames per second: 15 Hz at 30 fps, 120 Hz at 240 fps.

- **Fast** — amplifies what changes faster than the **Cutoff**: flicker, vibration, quick motion. With **Colors** and **Black and white** both off, the slower part disappears and the fast part is drawn on gray. With either one on, the picture stays and the amplified part is added to it. **Gain** makes the fast part stronger. Example: a vibrating machine or string. Note: at 240 fps under lamps you also see their flicker (100 Hz).
- **Slow** — the opposite of Fast. Only what changes slower than the **Cutoff** stays. Quick motion and noise blur away. With **Colors** or **Black and white** you see the picture itself. With both off, the still background turns gray and only what slowly moves stays, made stronger by **Gain** (1–20×). The **Gain** slider then takes the place of **Time**. A change that is the same over the whole frame is taken away. This keeps the camera from tinting the picture when it changes its own brightness and white balance. For the same reason, light that changes the same way everywhere also disappears. High gain (10× and more) is for very weak changes: a building or tree swaying, something bending under a load, breathing. Then the phone needs a stand, or the shaking hand is amplified too. Example: a shadow or light that moves slowly.
- **Band** — like Fast, but it amplifies only the speeds between the low and high limits. The rest disappears only in the gray view. On the phone both limits are one **Range** slider with two thumbs. On Windows they are **Low** and **High**. Example: breathing is about 0.2–0.5 Hz, a pulse about 1–2 Hz.
- **Spectrum** — shows how strong each speed is instead of the motion itself. Every frame is one speed: the first frames are the slow ones, the last are the fast ones. A bright spot means strong motion at that speed there. The limits choose which speeds appear, and gain makes the weak ones brighter. Black is the average strength and everything below it, white is the strongest. The spectrum is saved at 10 frames per second so every frequency can be seen.

On Windows the **Size** button shows the width and the duration in seconds. The height follows the width, so the picture keeps its shape. The defaults are 480 px and 10 seconds. **Original size** and **Whole clip** remove those limits. If the original clip does not fit in memory, it is processed in pieces and joined into one file.

**Black and white** and **Colors** turn on separately. With both off, the motion is drawn on gray.

Sound: in Fast, Slow, and Band the sound is copied from the original, because the frames and the speed stay the same. On Windows this needs ffmpeg (from `imageio-ffmpeg`, from PATH, or `ffmpeg.exe` next to the program). Spectrum has no sound, because its frames are frequencies, not moments in time. The preview plays the sound on both the phone and Windows.

While no clip is open, a small QR code at the bottom right holds a full guide to the buttons, modes and sliders (in the language of the flag). Click it to make it big and scan it with your phone. If GitHub has a newer version, an up arrow with its number shows at the bottom left. Click it to open the download page.
