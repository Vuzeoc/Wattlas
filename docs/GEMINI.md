# Google Gemini til Anlægstjek – trin for trin

Det her er frivilligt. Wattlas overvåger anlægget uden AI, og AI'en styrer ingenting. Den læser målingerne og peger på det, der ser anderledes ud, og Wattlas
regner efter.

Du skal bruge en Google-konto og ca. et kvarter. Du kan også bruge en anden AI, der er sat op i Home Assistant med en *AI-opgave* (AI Task), fx Ollama på din
egen computer. Så skal du kun læse fra trin 7.

## Før du begynder
- **Hvad sendes?** Tal for dine målinger de sidste 4 uger (6 uger, hvis du vælger *Udvidet*) og Wattlas' egne navne for dem. Ingen adresse, entitetsnavne eller
  noter. Du kan se hele teksten på siden, før du sender noget.
- **Hvor havner det?** Hos Google. På den gratis adgang skriver Google, at indholdet bliver brugt til at forbedre deres produkter. På den betalte skriver de, at
  det ikke gør. Vil du ikke have tallene ud af huset, så brug en lokal model.
- **Googles vilkår:** du skal være fyldt 18. Googles API er lavet til udviklere, og vilkårene har særlige regler for EU. Læs dem selv på
  [ai.google.dev/gemini-api/terms](https://ai.google.dev/gemini-api/terms), og vurdér, om gratis eller betalt adgang passer til dig.
- **Hvad koster det?** Det bestemmer Google, og det ændrer sig. Se trin 3.

## 1. Log ind på Google AI Studio
Gå til [aistudio.google.com](https://aistudio.google.com), og log ind med din Google-konto. Første gang skal du sige ja til Googles vilkår.

## 2. Opret et projekt og en API-nøgle
En API-nøgle er en lang kode, der giver Home Assistant lov til at spørge Gemini på dine vegne.
1. Åbn [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
2. Tryk *Create API key*. Nye brugere får et projekt med det samme. Ellers vælger eller opretter du et i vinduet
3. Kopiér nøglen

**Behandl nøglen som en adgangskode.** Del den ikke, heller ikke i et skærmbillede, i en Facebook-gruppe eller i et issue på GitHub. Er den kommet ud, så slet den
samme sted, og lav en ny.

## 3. Googles grænser og betaling
- Den gratis adgang har en grænse for, hvor mange gange du må spørge i minuttet og i døgnet. Den afhænger af modellen. Du kan se din egen på
  [aistudio.google.com/rate-limit](https://aistudio.google.com/rate-limit)
- Grænsen gælder for hele projektet. Bruger du den samme nøgle til andet i Home Assistant, fx en stemmeassistent, deles de om den
- Wattlas kender ikke din grænse. Siden *Anlægstjek* viser, hvor mange gange Wattlas har spurgt i dag og denne måned
- Vil du betale, slår du det til under *Set up billing* ved dit projekt. Googles priser står på
  [ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing). Du kan sætte et månedligt loft (*Monthly spend cap*) i AI Studio. Google
  skriver, at det kan være nogle minutter forsinket

## 4. Tilføj Google Gemini i Home Assistant
1. *Indstillinger → Enheder og tjenester → Tilføj integration*
2. Søg efter **Google Gemini**, og vælg den

   ![Søg efter Google Gemini](billeder/gemini/1-soeg.png)
3. Sæt nøglen ind, og tryk *Indsend*

   ![Feltet til API-nøglen](billeder/gemini/2-noegle.png)

## 5. Tjek, at der er en AI-opgave
Home Assistant laver selv en, der hedder **Google AI Task**. Du finder den under *Indstillinger → Enheder og tjenester → Google Gemini*.

Mangler den, så tryk *Tilføj AI-opgave* samme sted, og giv den et navn.

## 6. Vælg model
Lad *Anbefalede modelindstillinger* være slået til. Så bruger Home Assistant den model, den selv anbefaler, og det er nok til Anlægstjek.

Vil du vælge selv, så tryk på tandhjulet ved AI-opgaven, slå *Anbefalede modelindstillinger* fra, tryk *Indsend*, og vælg en model. En *Flash*-model er et godt sted
at begynde. Tjek på Googles prisside, om den er med i den gratis adgang.

## 7. Vælg den i Wattlas
1. *Indstillinger → Enheder og tjenester → Wattlas → Konfigurer*
2. Vælg *AI: hjælp til at fange uoverensstemmelser (valgfri)*

   ![Wattlas, Konfigurer](billeder/gemini/3-konfigurer.png)
3. Vælg **Google AI Task** i feltet *AI*

   ![Valg af AI, og hvor tit den må spørges](billeder/gemini/4-ai.png)

## 8. Vælg, hvor tit den må spørges
I det samme vindue:

| Valg | Betyder |
|---|---|
| *Deaktiveret* | AI'en bliver aldrig spurgt |
| *Kun manuel analyse* | Kun når du trykker *Spørg AI nu* |
| *Ugentlig* | Ca. 4 kald om måneden |
| *Daglig* | Ca. 30 kald om måneden |
| *To gange dagligt* | Ca. 60 kald om måneden |

*Ekstra analyse ved væsentlige afvigelser* er slået fra. Slår du den til, spørger Wattlas også, når den selv har fundet en ny advarsel. Du bestemmer, hvor mange
ekstra der højst må komme i døgnet. Den samme advarsel giver kun én ekstra analyse.

Begynd med *Kun manuel analyse*, så du kan se, hvad den svarer.

**Beskeder på telefonen:** kan Wattlas bekræfte det, AI'en peger på, kommer der én besked som ved de andre advarsler. Er der for lidt at gå ud fra, står det kun i
historikken. Telefonen vælger du under *Wattlas Styring → Overvågning*.

## 9. Se, om det virker
1. Åbn *Wattlas Styring → Anlægstjek*. Kortet *Spørg AI* er kommet frem
2. Tryk *Vis det, der sendes*, og læs teksten
3. Tryk *Spørg AI nu*. Det tager typisk under et minut

Sådan kan det se ud. Det er et simuleret hus, hvor noget er begyndt at bruge 1.600 W ekstra midt på dagen, og et svar fra Google Gemini:

![Spørg AI på Anlægstjek](billeder/ai_analyse.png)

Det er helt normalt, at der står, at den ikke pegede på noget. Det betyder ikke, at alt er i orden, kun at den ikke fandt noget, der holdt.

| Der står | Det kan du gøre |
|---|---|
| *Der skal mindst 14 dage med timetal til* | Vent. Home Assistant skal have målt i 14 dage |
| *AI'en svarede ikke brugbart* | Oftest er grænsen hos Google nået, eller nøglen er forkert. Grunden står i Home Assistants log. Wattlas venter længere og længere, før den selv prøver igen |
| Kortet *Spørg AI* er der ikke | Der er ikke valgt en AI i trin 7 |

## 10. Slå det fra igen
- Vælg *Deaktiveret* i trin 8, eller tøm feltet *AI*. Wattlas spørger ikke mere, og resten af overvågningen kører videre
- Vil du helt af med det, så slet *Google Gemini* i Home Assistant og nøglen i AI Studio. Det, der allerede er sendt, ligger hos Google efter deres regler
