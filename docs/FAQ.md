# FAQ

**Hvorfor lader den fra nettet midt på eftermiddagen?**
Fordi strømmen er billigere nu end i spidslasten kl. 17–21, og forskellen er større end tab og slid. Se *Planens logik*.
Fanen viser hver beslutning med priser og regnestykke.

**Er det en AI, der styrer mit batteri?**
Nej. Wattlas regner planen ud fra elpriser, nettarif, solprognose og husets forbrug og vælger den, der bliver billigst med de tal. Du kan vælge en AI til på siden
*Anlægstjek*. Den læser målingerne og peger på noget, der ser anderledes ud, og Wattlas regner efter. Den kan ikke ændre planen, en indstilling eller inverteren.

**Hvor lang tid går der, før Anlægstjek virker?**
Det, der kan ses direkte, fx netspændingen, virker fra første dag. Resten kræver mindst 14 gode dage at sammenligne med, og et langsomt fald 30. Har Home Assistant allerede målt
på din inverter i længere tid, bruger Wattlas de sidste 60 dage.

**Anlægstjek finder ingenting. Er alt så i orden?**
Ikke nødvendigvis. Den ser kun det, der bliver målt, og den melder først noget, når forskellen er klart større end det almindelige udsving. Kortet *Hvad overvåges* viser,
hvad den ser på hos dig.

**Den meldte noget, der ikke passer. Hvad gør jeg?**
Tryk på hændelsen under *Historik*, og vælg *Markér som fejlagtig*. Har du selv ændret noget, så vælg *Det er med vilje*.

**Hvad koster det at bruge AI?**
Det bestemmer den tjeneste, du vælger. Siden viser, hvor mange gange Wattlas har spurgt. Se [GEMINI.md](GEMINI.md).

**Hvorfor sælger den ikke fra batteriet?**
Som standard er det fravalgt (`set_nodischarge_to_grid`): kun overskudssol sælges, og kun når salgsprisen efter gebyrer er positiv.
Grunden er økonomien med danske priser: en kWh i batteriet sparer hele købsprisen (spot + nettarif + elafgift + moms), når huset
bruger den, mens et salg kun giver spotprisen minus gebyrer. Dertil går ca. 10 % tabt ind og ud af batteriet, og hver afladet kWh
slider (`number.wattlas_slid`). Salg fra batteriet kan derfor kun betale sig, når batteriet har mere strøm, end huset bruger, før det
fyldes igen – fx et stort batteri, et lille forbrug og en meget høj salgspris. *Planens logik* viser dagens tal under *Salg fra batteri*.
Med Deye via Solarman kan du slå salg fra batteriet til (eksperimentelt, se *Salg fra batteriet* i [BRUG.md](BRUG.md)) – og fra 1.1.1 også med
Deye via ESPHome (samme Deye-register, men ESPHome-vejen er ikke prøvet på en rigtig inverter endnu) og SunMate Pulse (tallet *workmode*,
hvis betydning er antaget, ikke målt), fra 1.1.3 Growatt og Growatt SPH og fra 1.1.5 SolaX, Sofar, Solis og Huawei (ingen af dem prøvet på
rigtige invertere). Deye parallel, Growatt SPF og Sonnen kan ikke – se [STYREKANALER.md](STYREKANALER.md).

**Hvad er målt, og hvad er antaget ved salg fra batteriet (Deye)?**
Målt på én Deye via Solarman (nat, uden sol): arbejdstilstanden skrives og læses tilbage med det samme; i *Export First* sælger batteriet
med det aktive programs effekt (at slå *Solar sell* fra stoppede det ikke, og en eksportgrænse på 20 kW var ikke bindende ved 1,5–3 kW –
en lavere grænse er ikke prøvet); *Zero Export To CT* stoppede salget inden for et minut; husets måling viste ca. 50 W under salget.
Målt på et anlæg med husforbrug (1.1.3): **Deye bruger programmets effekt i Export First som loft for batteriets afladning** – eksporten er
effekten minus huset (fx effekt 9000 W → batteri ca. 9,3 kW, eksport ca. 8,9 kW med et hus på ca. 300 W). Wattlas starter derfor på planens
eksport (ud over solen) plus husets forbrug og retter effekten efter den målte eksport i næste runde – også rigtigt for en inverter, der læser effekten som
eksport (så trækkes batteriets afladning ned i næste runde).
**Antaget, ikke målt:** at Deye selv stopper ved programmets SOC, hvis Home Assistant dør midt i et salg (ellers er bunden inverterens
egen *Battery → Low Batt* – sæt den, før du slår salget til); at et program med 0 W ikke sælger i Export First (det
gør et programskift midt i et salg sikkert); at dine andre arbejdstilstande end *Zero Export To CT* også stopper salget; om det er husets
eller nettets måling, der er forkert under salget (tallene passer sammen – Wattlas' husprognose springer salgets halve timer over, men
forbrugstællerne og *Sparet i dag* bruger husets måling, som den er); og hvad den gør, når solen skinner. Derfor er indstillingen
eksperimentel og slået fra som standard. **SunMate:** tallene (0 = salg, 2 = Zero export to CT) er antaget; hvert salg bekræftes på den målte eksport, og *max sell power* (som Wattlas ikke skriver) kan begrænse salget. **Deye via ESPHome:** intet er målt endnu – ESPHome skriver det samme register (*Selling first* =
Export First), men om skrivningen og tilbagelæsningen opfører sig som antaget, viser først den målte effekt hos den første bruger.

**Der er kommet en ny version, men jeg kan ikke se den?**
Markedspladsen tjekker Wattlas for nye versioner hvert andet døgn (og ved genstart). Vil du se den med det samme, så tryk
*Markedspladsen → Wattlas → ⋮ → Opdater oplysninger*.

**Kan jeg bruge Wattlas uden at den styrer?**
Ja. Lad `Wattlas styrer` være slået fra. App, økonomi, historik og planens logik virker stadig, når
`binary_sensor.wattlas_konfigureret` er on. Det er en god måde at se planen an på i nogle dage.

**Hvad sker der, hvis Home Assistant genstarter eller går ned?**
Inverteren kører videre med de sidst skrevne tidsprogrammer. Efter genstart rydder Wattlas op og sætter selvforbrug,
indtil målinger og plan er friske igen. Derefter genoptager den automatisk.

**Hvad med sommer- og vintertarif?**
Vælg dit netselskab under Indstillinger → Enheder og tjenester → Wattlas → Konfigurer → *Netselskab*. Så henter Wattlas nettarif,
elafgift og Energinets tariffer hver dag fra Energinets åbne liste, også når de skifter. Ellers retter du selv de tre
nettarif-helpers og elafgiften; Wattlas minder dig om det 1. januar, 1. april og 1. oktober.

**Hvad sender Wattlas, når den henter tariffer?**
Normalt ét kald om dagen til `api.energidataservice.dk` med netselskabets nummer og tarifkoder (også efter en genstart, hver time hvis det
mislykkes, og når du vælger netselskab). Ingen adresse, målernummer eller nøgle. Energinet
gemmer den IP-adresse, kaldet kommer fra, i 3 måneder. Vælger du at taste selv, sendes intet.
Data: Energinet (www.energidataservice.dk), CC BY 4.0.

**Hvad sender Wattlas, når den henter benzinprisen?**
Kun for en plug-in-hybrid: ét kald i timen til `mobility-prices.ok.dk` efter OK's åbne prisliste. Der sendes intet om dig, huset eller bilen, men OK kan se den IP-adresse,
kaldet kommer fra. Slå *Hent benzinprisen automatisk* fra i *Konfigurer → Bilen*, så stopper kaldene. Første gang du sætter en plug-in-hybrid op, hentes prisen én gang som forslag, før du kan slå det fra.

**Hvorfor kan Wattlas ikke hente mit netselskabs tarif?**
Den skal være *Nettarif C* (husholdninger) med de tre tidsrum 0–6, 6–17/21–24 og 17–21. Er der fejl på listen, er prisen 0, eller står
selskabet der ikke, beholder Wattlas de seneste tal og viser en reparation, hvis hentning er slået til. Tast dem selv imens.

**Min inverter er ikke Deye.**
Se [STYREKANALER.md](STYREKANALER.md). Kan den styres fra HA med lade-/afladegrænser og tidsprogrammer, kan der skrives
en styrekanal til den.

**Kan jeg bruge et højvolt-batteri?**
Ja, med Huawei-, Growatt- (ikke enfaset SPH og SPF), SolaX-, Sofar- og Solis-kanalen: de regner selv om (med en fast regnespænding på 50 V), og batteriets eget BMS
passer på spændingen. Batteriets spænding, fx 600–980 V, betyder ikke noget for Wattlas; planen bygger på SOC og de grænser for strøm og effekt, du skriver i opsætningen.
De øvrige kanaler kræver et 48 V-batteri, og dér er spændingsvinduet 45–58 V en sikkerhedsgrænse.

**Hvor ser jeg, hvad Wattlas har gjort?**
*Overvågning* viser alarmer og de seneste beskeder. Logbogen viser hver skrivning (`emhass.solsalg`, diagnoselog).
*Planens logik* viser planen, reguleringen følger.

**Kan Wattlas styre min varmepumpe, mine radiatorer eller min ladestander?**
Ladestanderen: ja. Elbil-laderen har sin egen styring med strøm i ampere, solladning og afgangstid – se [ELBIL.md](ELBIL.md).
Varmepumpe og radiatorer kun med tænd/sluk: der er op til tre *fleksible forbrugere* (en kontakt, fx varmtvand eller pool, som planen lægger i de bedste
timer), og Wattlas' priser, plan og soloverskud er almindelige sensorer, du kan bruge i dine egne automationer.
[OM_WATTLAS.md](OM_WATTLAS.md) viser, hvordan udviklerens eget hus gør. Færdige koblinger står højt på ønskelisten –
skriv gerne, hvad du har.

**Hvordan melder jeg en fejl?** Hent *Download diagnostik* under Indstillinger → Enheder og tjenester → Wattlas → ⋮, og vedhæft filen
til et issue på Wattlas' GitHub-side. Den rummer styrekanalen, dine tal og Wattlas' egne tilstande – ikke adresse,
nøgle, token, placering, navne eller dine egne entiteter. Kig den gerne igennem, før du sender den.
