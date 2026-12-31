# Ændringer

Wattlas er i **alpha**: den kører dagligt hos udvikleren, men er ikke afprøvet i mange huse endnu.

## 1.1.18 – Growatt: hvilet skifter ikke længere frem og tilbage · elbil: laderen siger "sat i", men bilen er kørt
- **Growatt (GEN4/VPP): batteriet bliver i hvil på 1 %.** Målt hos en ejer af en MOD 10KTL3-XH med 1.1.17: ét minut med *VPP Power* 1 % og ti minutter med 0 % i ring, 69 skift på 19 timer. Ved 0 % aflader inverteren 350–580 W, og noget af det bliver solgt
  - Årsag: Wattlas sætter loftet *VPP AC Charge Max Power 2* til 0,2 kW, men inverteren viser det som 0 bagefter. Wattlas troede så, at loftet ikke var taget imod, og gik tilbage til 0 %. Nu afgør det, der vises, ikke hvilet. 0 % bruges kun, når skrivningen fejler, eller når loftet eller *VPP Allow AC charging* ikke findes eller ikke kan læses
  - Viser inverteren noget andet end 0,2 kW, sendes loftet igen hvert minut. Det gemmes ikke i inverterens hukommelse
  - Går Wattlas fra hvil til inverterens egen drift, slås fjernstyringen nu fra, før *VPP Power* sættes til 0. Før var inverteren kort på 0 % med fjernstyringen til. Nødstoppet sætter stadig 0 først, så en ladning stoppes, også hvis resten fejler
  - Om 0,2 kW er nok til et batteri på 20 kWh, vides ikke endnu. Samme ejer så 0–500 W afladning i de korte minutter på 1 %. Virker loftet slet ikke, kan batteriet i stedet lade lidt fra nettet (andre har målt 115–330 W)
  - Prøvet i test mod en falsk inverter, der viser loftet som 0, ikke på en rigtig
- **Elbil: Wattlas opdager nu, at bilen er kørt, også når laderen ikke gør.** Set hos udvikleren 28/12: bilen kørte kl. 06:05, men laderen blev ved med at melde *Finishing*. Wattlas regnede så med en tom bil, der manglede 61 kWh, og prøvede at starte den igen og igen til kl. 13:20
  - Siger bilens eget stik, at den er taget ud, er bilen kørt hjemmefra, og har laderen ikke meldt noget nyt i 5 minutter før det, regnes bilen som kørt: ude af planen og ingen startforsøg. Holder bilen hjemme, gælder laderen som før. Blev bilen sat i mere end en halv time fra laderen, sidder den nok i et andet stik, og så gælder laderen også
  - Det slutter, når laderen melder noget nyt (også efter en genindlæsning) eller giver strøm, eller når bilen er sat i hjemme igen. Vælger du *Lad nu*, prøves der altid
  - Kræver, at bilens stik og placering er valgt i opsætningen, og at bilen har siddet i laderen, siden Home Assistant sidst startede. Ellers er alt som før
  - Prøvet i test, ikke på en rigtig lader

## 1.1.17 – sælg solen først, når prisen er høj (eksperimentel) · Growatt: batteriet hviler uden at aflade
- **Ny mulighed: sælg solen først, når prisen er høj.** Er salgsprisen højere om morgenen end midt på dagen, sælges morgensolen, og batteriet fyldes af solen senere samme dag. Før ladede inverteren altid batteriet først, også når planen hellere ville sælge
  - Slået fra som standard. Findes under *Styring → Indstillinger til optimeringen* med *Avanceret* slået til
  - Growatt (GEN4/VPP), SolaX, Solis og Deye via Solarman. De tre første går selv tilbage til normal drift, hvis Home Assistant går ned
  - Deye kan ikke det. Der sænker Wattlas batteriets højeste ladestrøm til 10 A, mens solen sælges, og sætter dit eget tal tilbage bagefter. Dør Home Assistant imens, lader batteriet kun med ca. 500 W, til Home Assistant kører igen
  - Deye via ESPHome, to Deye i parallel og SunMate er ikke med
  - Kun når salget giver mindst 10 øre mere pr. kWh, og prognosen giver mindst halvanden gang den sol, batteriet mangler. Kommer solen alligevel ikke, er batteriet mindre fyldt om aftenen
  - Wattlas måler, om batteriet faktisk står stille. Gør det ikke det, eller falder solen, får batteriet solen igen
  - Giver mest med meget sol, og når der ikke sælges fra batteriet. Om vinteren er der næsten intet at hente
  - Prøvet i test mod falske invertere, ikke på en rigtig
- **Growatt (GEN4/VPP): batteriet hviler nu med *VPP Power* 1 % i stedet for 0 %.** Set hos en bruger med en MOD 10KTL3-XH: ved 0 % går inverteren i *Grid First*, aflader 400–430 W og sælger det
  - Wattlas sætter samtidig loftet for ladning fra nettet (*VPP AC Charge Max Power 2*) til 0,2 kW og *VPP Allow AC charging* til. Dine egne indstillinger af begge huskes og sættes tilbage, når Wattlas slipper – loftet også efter en ladning fra nettet, hvor det før blev stående på Wattlas' tal
  - Tager inverteren ikke imod loftet eller tilladelsen, hviler batteriet med 0 % som før
  - Tallene kommer fra en ejer af en MOD 8KTL3-XH, der har målt dem i en uge. De er ikke prøvet gennem Wattlas på en rigtig Growatt. Et større batteri kan kræve et andet loft
  - En trefaset GEN3 uden loftet hviler med 0 % som før
- **Growatt (GEN4/VPP og trefaset GEN3): skyer skifter ikke længere tilstanden hele tiden.** Hos samme bruger skiftede inverteren 5–6 gange på 13 minutter. Med soloverskud slippes batteriet stadig med det samme, men det hviler først igen, når overskuddet har været væk i 5 minutter. Imens kan batteriet dække huset. Mangler huset over 1000 W, eller er batteriet nede på reserven eller planens mål, hviler det med det samme. Prøvet i test mod en falsk inverter, ikke på en rigtig

## 1.1.16 – Growatt: husbatteriet kan lade fra nettet, mens en trefaset elbil lader · elbil: en bil, der selv holder op, er færdig
- **Growatt: husbatteriet kan nu lade fra nettet samtidig med en elbil, der lader på tre faser.** Growatt melder ikke strømmen pr. fase, så Wattlas regner med den værste fase: hele husets forbrug på én fase. Elbilen tælles med i husets forbrug, så en bil på 10,7 kW gav et skøn på ca. 12 kW på én fase. Ved 25 A var der så ingen plads, og batteriet stod stille, til bilen var færdig (set hos en bruger)
  - Har laderen selv målt, at bilen lader på tre faser, regnes bilen nu ligeligt på de tre faser. Resten af huset regnes stadig på én fase
  - Kræver, at laderen er sat op i Wattlas, at laderprøven har vist, at den sidder i husets måling, og at den melder strøm pr. fase: OCPP med strøm på L1–L3 eller Easees sensor *Current*. Uden det, med én fase, eller når laderens melding er over 2 minutter gammel, er alt som før
  - Der lades stadig kun det, fasegrænsen giver plads til: med en bil på 10,7 kW og 25 A er det ca. 2,5 kW til batteriet
  - Holder bilen op, regnes et fald i husets forbrug som bilen, til laderen har meldt to nye tal (den melder typisk hvert minut, og første tal kan være fra før stoppet). Ellers kunne skønnet være for lavt i op til et minut
  - Når Wattlas selv styrer bilen, kan ordren gå op og ned, fordi laderens tal kommer efter husets måling. Det giver mindre strøm, aldrig mere
  - Prøvet i test, ikke på en rigtig Growatt
- **Elbil: en bil, der selv holder op, når den er fuld, er færdig.** Set hos udvikleren natten til 24/12: bilen var fuld kl. 04:45, men Wattlas regner med 10 % tab fra laderen til batteriet, og skønnet manglede 1,9 kWh. Wattlas prøvede så at starte en ny ladning hvert 5. minut i seks timer, og laderen afviste hver gang
  - Har bilen ladet, og holder den selv op, mens laderen giver strøm, og mangler Wattlas' skøn højst 15 % af bilens batteri, prøver Wattlas én gang mere efter en halv time (en pause fra laderen, solen eller bilens app ser ens ud). Siger laderens status *SuspendedEVSE* (laderen holder selv igen), tæller stoppet ikke. Tager bilen heller ikke strøm dér, er den færdig: ude af planen og startes ikke igen, før den tager strøm igen, stikket tages ud (laderens eller bilens eget), målet hæves, eller bilen selv melder en procent mere end 15 point under målet. *Lad nu* prøver stadig, og fanen Elbil siger det
  - Holder bilen op længere fra målet, kan den vente på sin egen tidsplan. Så prøver Wattlas igen efter en halv time som før
  - Kræver, at bilen og dens procent er kendt (*Konfigurer → Bilen*)
- **Elbil: afviser laderen start efter start, holdes en pause på en halv time** efter tre afviste i træk, i stedet for et nyt forsøg hvert 5. minut. Det gælder også uden bil sat op. Er laderens integration helt nede, gælder beskeden om, at laderen ikke svarer, som før
- **Elbil: bilens procent og det ladede glemmes ikke, når fristen passerer, mens bilen sidder i.** Før blev det ladede nulstillet, og bilens sidste procent blev brugt igen, som om den var ny. Bilens tal i Home Assistant havde hængt siden kl. 00:10 (27,5 %), så der pludselig manglede 17,7 kWh til en fuld bil, og planen lagde en ladning ind midt på dagen. Nu regner Wattlas videre fra bilens sidste procent og det, der er ladet siden, til bilen melder en ny procent eller stikket tages ud. Kan Wattlas ikke se laderens stik, begyndes der forfra som før, for bilen kan have været væk
- Prøvet i test, ikke på en rigtig lader. "Færdig" og den huskede procent glemmes ved en genstart af Home Assistant (som før)
- Plangrafens forklaring siger nu "lys = under 1 kW" (før "svag")

## 1.1.15 – elbil: rolig solladning over OCPP, en lader, der går tavs, og Easee på én fase i solen
- README og FAQ: hvilke ladere Wattlas finder selv, at højvoltbatterier virker med Huawei, Growatt, SolaX, Sofar og Solis, at EMHASS-app'en kan erstattes af den lette hjerne, og hvilken Home Assistant-version der kræves. FAQ sagde fejlagtigt, at en ladestander kun kan tændes og slukkes. STYREKANALER: Growatt kun via solax_modbus, Modbus TCP via donglen og MOD TL3-HU (kræver VPP-protokol 2.05; prøvet i test mod en falsk MOD 15KTL3-HU, ikke på en rigtig)
- **Solladning over OCPP går ikke længere op og ned.** En OCPP-lader melder sin effekt ca. hvert minut, og efter en genforbindelse nogle gange slet ikke. Husets måling viser derimod bilens strøm med det samme. Wattlas regnede med laderens gamle tal og kunne skifte frem og tilbage, fx mellem 13 og 7 A. Meldte laderen midt i, at bilen kom op i strøm, kunne ladningen også stoppe og begynde forfra 5 minutter efter
  - Er laderens tal fra før den seneste ændring eller over 2 minutter gammelt, regner Wattlas nu med det, bilen tog sidst i samme ladning (ellers fuld strøm på alle faser). Går solen væk, stoppes der stadig, også når laderen ikke melder noget. *Forventet ladeeffekt* bruges ikke her: en bil med egen grænse ville ellers starte og stoppe
  - Strømmen hæves ikke, før laderen har set bilen trække. Det dækker en bil, der begynder inden for ca. et minut; en langsommere kan stadig stoppe og starte forfra én gang
  - Et tal, der er større, end strømmen kan give, læres ikke
  - Lige efter en ændring er husets måling nogle sekunder bagud. Det bliver ikke længere taget for mindre sol
  - Melder laderen ikke noget, og skal strømmen ned under det, den sidst meldte, stopper Wattlas ladningen og prøver igen efter en halv time, som før. Så kan det ikke ses, om laderen følger med
  - Det gælder kun regnestykket for solen. Pladsen på faserne, importgrænsen og vagten bruger stadig kun det, der er målt
- **Stikket ud og i (OCPP): begynder laderen selv at lade, får den Wattlas' strøm med det samme.** Grænsen i OCPP gælder kun for én ladning. Begyndte laderen selv en ny, selvom Wattlas havde stoppet den, opdagede Wattlas det først, når effekten var målt. Nu sendes stoppet (eller den valgte strøm), så snart den nye ladning ses
- **Ingen falsk besked om, at laderen ikke svarer, når stikket tages ud midt i en ladning.** Afviser laderen et stop på en ladning, der allerede er slut, sendes det ikke længere igen hvert 10. sekund. Svarer den slet ikke, eller lader den stadig, er det en fejl som før
- **Ladere med kun et strøm-tal får 0 A sendt igen, når stikket sættes i,** som Easee har fået siden 1.1.11
- **Ingen falsk besked "EMHASS periode følger ikke planen", mens bilen lader.** Når bilen lader fra elnettet, holder Wattlas med vilje batteriet på husets eget forbrug (fra 1.1.13). Kontrollen kendte ikke den regel og meldte fejl. Nu melder den kun, hvis programmet tillader mere afladning end planen, for så lader batteriet bilen
- **Rettet efter gennemgang (OCPP):** skriver en genforbindelse laderens gamle tal igen lige efter en sænkning, stopper Wattlas og prøver igen senere i stedet for at melde "over grænsen" for altid. Et afvist stop sluges ikke, når laderens effekt har ændret sig efter *Available*. Et tal fra en tavs lader sletter ikke længere laderprøven, når bilen holder op. Efter *Slip laderen* sendes der ikke et gammelt stop ved lukning. Nødstoppet stopper også en ladning, som Home Assistant har glemt nummeret på
- Prøvet mod en falsk lader, ikke på en rigtig. Ladere uden OCPP regner solen som før
- **Ny vagt: en elbil-lader, der går tavs.** Hos udvikleren stod en OCPP-lader 14 timer uden at melde noget, mens Home Assistant stadig viste *Available*. Bilen fik ingen plan, og ingen fik det at vide
  - Nu får du besked og en reparation, når laderen ikke har meldt noget i 15 minutter, når dens status eller effekt har været utilgængelig i 15 minutter, eller når bilen siger, at den er sat i og er hjemme, mens laderen siger, at der ikke er noget stik. Du får besked igen, når den svarer
  - OCPP: Wattlas genindlæser selv laderens integration, højst én gang i timen og 3 gange i døgnet, aldrig i skygge eller på *Fra*. Kan slås fra på fanen Elbil. Beskeden kommer, når genindlæsningen ikke har hjulpet i 15 minutter
  - Vagten ændrer ikke ladningen
  - Prøvet i test med Home Assistants OCPP-integration og en falsk lader, der går tavs. Ikke prøvet på en rigtig lader, der går tavs
- **Hold musen over *Pris og batteriniveau* (eller tryk og træk med fingeren) for at se halvtimens tal:** tid, hvad batteriet gør, købs- og salgspris, batteriniveau, elbilen og elnettet. *Energi pr. halvtime* viser også sol og hus. På telefonen bliver boksen stående, til du trykker ved siden af grafen. Lodret rul virker som før. Piletasterne flytter markøren
- **Easee: én fase i solen (eksperimentel, slået fra fra start).** En trefaset bil kan ikke lade på under ca. 4,1 kW sol. Slår du *Én fase i solen* til på fanen Elbil, sætter Wattlas en Easee på én fase, når solen i 3 minutter rækker til én fase, men ikke til tre, og tilbage til dit eget fasevalg, når solen rækker igen
  - Kun i solen, og kun med en bil, der er set lade på tre faser. En enfaset bil og en bil, der lader efter planen eller med *Lad nu*, rører Wattlas ikke ved
  - Dit fasevalg kommer tilbage straks ved planen, *Lad nu*, stik ud, *Slip laderen*, skygge og fjernelse. Laderen står på 0 A, og bilen skal være målt stillestående, før fasevalget skrives. Højst seks skrivninger i døgnet
  - Lader bilen stadig på tre faser efter skiftet, går laderen tilbage og skifter ikke mere i den ladning
  - Kræver Easee-integrationens sensor *Phase mode*. Prøvet mod en falsk Easee, ikke på en rigtig. Andre ladere skifter ikke
  - Er Easees sensor *Current* slået til, ser Wattlas nu også, om bilen lader på én eller tre faser – også med kontakten slået fra, som med en OCPP-lader
- **Ringen "Sparet i dag" på Live viser nu målet som en hel cirkel.** Før var en hel cirkel det dobbelte af målet, så 26 af 29 kr. kun fyldte lidt under halvdelen

## 1.1.14 – elbil: vælg selv afgangstid, og en lader, der holder op med at melde
- **Elbil: du vælger selv, om bilen skal have en afgangstid.** Slå kontakten ved *Klar kl.* på fanen Elbil fra, så lader bilen, når det er billigst. Den er til fra start, så alt er som før
  - Uden afgangstid vælger Wattlas det billigste sammenhængende stræk i de priser, den kender, og det tidligste, når prisen er den samme. Bilen er ikke lovet færdig til en bestemt tid, og den lades ikke uanset prisen: den kan springe en nat over, hvis næste middag er billigere, og uden en plan starter den ikke af sig selv. Fanen siger hvorfor, når der ingen plan er
  - Om formiddagen venter Wattlas på morgendagens priser (ca. kl. 13), så bilen ikke får dyre dagtimer, før nattens priser er kendt. En ladning, der er i gang eller allerede lagt i planen, bliver stående. Kommer der billigere timer, når de nye priser er kendt, kan den blive flyttet til dem
- **Elbil: du kan give bilen sin egen afgangstid lørdag og søndag.** Slå *Egen tid i weekenden* til under *Klar kl.* på fanen Elbil. Dagen, bilen skal være klar, bestemmer: natten til lørdag bruger weekendens tid, natten til mandag hverdagens. Kontakten er slået fra fra start, så alt er som før. Helligdage og ferie regnes ikke med
- **Elbil: holder en OCPP-lader op med at melde sin effekt, går strømmen ikke længere op og ned.** Set efter en genforbindelse: laderen sendte sit gamle tal (8 A) igen og så ingen målinger i 12 minutter, mens bilen ladede med 16 A. Wattlas regnede bilens strøm som husets og skruede ned til 9 A og op igen
  - Har laderens effekt ikke ændret sig i 3 minutter, holdes den strøm, Wattlas har bedt om, og den skrues ned straks, hvis en fase eller importen er målt over grænsen. Andre ladere end OCPP er som før (nogle melder kun, når tallet ændrer sig). Gælder *Auto* og *Lad nu*; i *Solladning* følger strømmen stadig solen, og regnestykket bruger det gamle tal
  - Har tallet ikke rørt sig, siden strømmen blev skruet ned, låser vagten ikke længere laderen på *over grænsen*. Den stopper og prøver igen efter en halv time
- **Elbil: lader bilen videre på et skøn (mål 100 %), er den nu med i planen.** Før var den ude af planen i den sidste del af ladningen. Planen får resten af skønnet, højst en times ladning ad gangen. *Mangler* på fanen Elbil viser stadig bilens egen rest
- **Elbil: en genforbindelse nulstiller ikke længere ladningen.** En OCPP-lader kan melde *Available* i et par sekunder, når den forbinder igen, selvom bilen sidder i og lader. Ramte Wattlas' tjek det øjeblik, talte det som stikket ud: det ladede blev nulstillet, og *Lad nu* gik til *Auto*. Nu skal *Available* have stået i 15 sekunder. Imens holdes strømmen, som den er – men er en fase eller importen over grænsen, skrues der ned med det samme
- **Elbil: Wattlas lærer ikke bilens ladeeffekt af et gammelt tal fra en OCPP-lader.** Efter en ændring af strømmen skal laderen have målt noget andet end før ændringen. En genforbindelse, der skriver det gamle tal igen, tæller ikke. Andre ladere er som før
- **Prøvet sådan:** kun i tests (ladning uden afgangstid, weekendens tid hen over fredag, lørdag, søndag og mandag, *Available* i et par sekunder under en ladning, det gamle tal, der skrives igen ved en genforbindelse, og faserne under grænsen). Planen uden afgangstid er også prøvet mod rigtig EMHASS i en test-installation. Ikke prøvet på en rigtig lader, der forbinder igen eller holder op med at melde

## 1.1.13 – forventet ladeeffekt og automatisk benzinpris
- **Elbil: ladetiden passer nu for en bil, der kun lader på én fase** (mange plug-in-hybrider). Før regnede Wattlas med laderens tre faser, indtil bilen var i gang:
  16 A blev vist som 11 kW, også når bilen kun tager godt 3 kW, og bilen kunne gå for sent i gang til at blive færdig
  - Nyt felt på fanen Elbil: **Forventet ladeeffekt** (kW). Skriv den selv, eller lad Wattlas måle den, første gang bilen lader. Tager bilen mere eller mindre, end du skrev, retter Wattlas tallet
  - Tallet bruges kun til ladetiden og planen. Det sænker aldrig strømmen: en gæst med en trefaset bil får laderens fulde strøm
  - Wattlas lærer kun af en måling, laderen har meldt efter den seneste ændring af strømmen, og aldrig mere end laderens egen strøm pr. ampere. Et tal, der ikke kan gemmes, standser aldrig styringen. En bil, der tager mindre end én fase (fx en enfaset 16 A-bil på en 32 A-lader), læres også
- **Plug-in-hybrid: benzinprisen hentes nu automatisk** hver time – listeprisen på Blyfri 95 hos OK. Det gælder også, hvis du allerede har sat en plug-in-hybrid op.
  Vil du skrive prisen selv eller sætte den med en automation, så slå det fra i *Konfigurer → Bilen*. Uden en plug-in-hybrid hentes intet
- **Du kan se, hvornår bilen skal lade.** Under *Klar kl.* på fanen Elbil står tidsrum, kWh og cirka hvad det koster, i stedet for en liste af klokkeslæt.
  I *Planens logik* har bilen sin egen farve i begge grafer, sin egen forklaring og tæller med i *uden batteri*
- **Ny knap på Live: *Lad nu* under elbilen.** Den lader med det samme med fuld strøm og skruer kun ned, når faserne kræver det. Mens *Lad nu* er valgt, hedder knappen *Stop* og går tilbage til *Auto*.
  Knappen vises, når bilen er sat til
- **Ændret: *Lad nu* gælder nu kun denne ladning.** Når bilen har ladet og ikke tager mere, eller stikket tages ud, vælger Wattlas selv *Auto* – også hvis du kom fra *Solladning* eller *Stop*.
  Før blev *Lad nu* stående, så bilen også næste gang ladede med det samme, uanset prisen. Har din lader ingen status, der viser stikket, skiftes der kun, når bilen er fuld
- **Elbil: en ladning, Wattlas har startet i *Auto*, fortsætter nu til målet i ét stræk.** Før kunne en ny plan midt i ladningen, en grænse, der lige blev krydset, eller fristen stoppe bilen, så den startede og stoppede flere gange om natten. *Stop*, stikket ud, målet nået, prisreglen mod benzin og en fejl stopper den stadig
  - I planen er bilen nu én sammenhængende blok, også i Wattlas' egen lette hjerne, og en ladning, der er i gang, planlægges fra nu af. En plug-in-hybrid, hvis billige timer ligger i flere stykker, planlægges som før
  - Efter at strømmen er hævet, holder Wattlas den, til laderen har målt igen (højst 100 s), så længe ingen fase er over grænsen. Før faldt den igen, fordi laderens gamle måling fik pladsen til at se for lille ud
  - Passerer fristen midt i ladningen, starter målet ikke forfra: det ladede nulstilles først, når ladningen er slut. En laderfejl og skygge slutter også ladningen
  - Er målet 100 %, stopper et skøn over bilens procent (sidste kendte procent plus det ladede) ikke en bil, der stadig tager strøm, så længe der er ladet højst 15 % af bilens batteri mere end skønnet. Den målte procent, eller at bilen holder op med at tage strøm, stopper den. Under 100 % gælder skønnet som før
  - Har laderen en måling af strømmen pr. fase, bruger Wattlas den til at se, om bilen lader på én fase (kun når den passer med laderens effekt). Før kunne en inverter, der udligner faserne, skjule det, og bilen fik for lidt strøm
- **Elbil: *Kun fra elnettet* tager ikke længere batteriet fra huset (Deye og Huawei).** Ville planen bruge batteriet til huset, dækker batteriet stadig husets eget forbrug, og kun bilens strøm købes fra nettet. Før købte Wattlas hele husets forbrug fra nettet, mens bilen ladede. På de andre invertere er programmets effekt ikke et loft for afladningen, så dér er det som før
- ***Planens logik*: en opladning på under 1 kW tegnes svagt.** Søjlens højde er prisen, så en meget lille opladning lignede før en hel ladetime
- ***Højeste strøm* på fanen Elbil hedder nu *Laderens maks***. Den gælder alle biler
- ***Klar til tid* hedder nu *Auto*** og står først. Den virker som før
- **Growatt:** vejledningen siger nu, at Growatts egen AI-styring (*Smart AI*) skal være slået fra, før Wattlas styrer
- **Prøvet sådan:** laderprøven er kørt på en rigtig lader med en rigtig plug-in-hybrid (én fase) bag en Deye, der udligner faserne: *Lad nu* gav 16 A med laderens fasemåling (før 7 A). Bilen som én blok er prøvet mod en rigtig EMHASS 0.20 i en test-installation. En hel nat med planen er ikke kørt på en rigtig bil endnu. Rettelserne efter review og audit (læring af ladeeffekten, hold efter en hævning, batteriet til huset på Deye og Huawei, plug-in-hybrid fra nu) er kun prøvet i tests

## 1.1.12 – plug-in-hybrid: strøm mod benzin
- **Plug-in-hybrid: *Klar til tid* kan lade kun, når strøm er billigere end benzin.** Skriv bilens forbrug på strøm og benzin under *Konfigurer → Bilen*, og
  benzinprisen på fanen Elbil. Wattlas viser grænsen i kr./kWh. I dyrere timer lades der ikke, heller ikke for at nå at blive fuld – resten kører du på benzin
  - Kender Wattlas ikke elprisen, lades der ikke fra nettet i *Klar til tid*
  - *Lad nu* lader stadig uanset prisen. I *Solladning* bruges tilskuddet fra nettet eller husbatteriet ikke i timer, hvor benzin er billigst
  - Har du ikke en plug-in-hybrid, er intet ændret
- **Nyt punkt: *Konfigurer → Bilen*.** Vælg eller ret bilen uden at prøve laderen igen. Prøver du laderen igen, beholdes bilen
- **Bilens procent bruges kun, når bilen er hjemme**, hvis bilen har sin placering i Home Assistant. Før var det nok, at stikket sad i bilen, også et andet sted.
  Har du allerede valgt bilen, så åbn *Konfigurer → Bilen* og vælg dens placering
- **Rækkevidden på strøm vælges før den samlede** med benzin. Du kan også selv vælge den
- *Planlagt* på fanen Elbil viser ikke længere gamle timer, når bilen ikke er med i planen mere
- **Wattlas viser, når laderen selv melder en fejl** (OCPP: *Faulted*), og starter den ikke imens. Før stod der bare *Stoppet* eller *Venter*
  - Viser Home Assistant stadig den sidste effekt, mens laderen melder fejl, tæller den ikke længere med i *Ladet*, og laderen skal ikke prøves igen bagefter
- **Historik på Anlægstjek viser kun det, du ikke har læst.** Læste hændelser ligger under *Vis læste*, hvor der også står, hvor mange af dem der stadig er i gang
- **Bilens seneste procent huskes ved korte udfald.** Faldt bilens sky ud, kunne Wattlas gå over til det valgte antal kWh og starte en bil, der var færdig
- **Prøvet sådan:** hybrid-ladningen og laderens egen fejl er prøvet i tests og i en test-installation af Home Assistant med en falsk lader og bil. Ikke på en
  rigtig bil eller lader endnu

## 1.1.11 – overvågning af hele anlægget, historik og valgfri AI
- **Ny side: *Anlægstjek* i Wattlas Styring.** Wattlas finder selv målingerne på inverteren og sammenligner dem med det, der er normalt hos dig: strenge,
  batterier, netspænding, inverterens tab og temperatur, varmepumpe, husets forbrug og elbil-laderen. Siden viser, hvad der overvåges, og hvad der ikke kan
  overvåges hos dig og hvorfor. Det er almindelige regnestykker og kræver ingen AI
  - Det, der kan ses direkte, meldes med det samme, fx en streng uden spænding, mens de andre har sol. Det gradvise kræver mindst 14 gode dage
  - Dage med en fejl tæller ikke med i det normale
  - Findes der timetal i Home Assistant, bruger Wattlas de sidste 60 dage, så den ikke begynder forfra
  - Under *Konfigurer → Overvågning* vælger du varmepumpens elmåler, en ekstra enhed eller målinger, der ikke skal overvåges
- **Historik på Anlægstjek.** Hændelser bliver gemt med det målte, det forventede, perioden, mulige årsager og de sendte beskeder. Aktive bliver stående, til de er
  løst. Overståede gemmes i 12 måneder, eller længere hvis du vil. Du kan ignorere en hændelse, markere den som fejlagtig eller skrive en kendt årsag
- **Seks regnestykker på den sidste uge.** Hver morgen regner Wattlas efter, om batteriet fik den strøm, det plejer, om målingerne passer sammen, om batteriet taber meget
  strøm, om reserven er for høj, om sol sælges billigere, end strøm købes, og om huset bruger mere end før. Kan noget ikke regnes, står der *Ikke tjekket*
- **AI kan hjælpe med at finde fejl (valgfri, slået fra).** Den kan ikke ændre eller styre noget. Du vælger selv AI'en og hvor tit den må spørges: kun når du
  trykker, ugentligt, dagligt eller to gange dagligt
  - Den får timetal for målingerne og Wattlas' egne navne for dem. Du kan se teksten på siden
  - Den svarer ved at vælge fra lister. Wattlas regner hvert svar efter på lignende dage, og holder det ikke, bliver det smidt væk. Den kan ikke selv give en advarsel
  - Sådan sætter du Google Gemini op: [docs/GEMINI.md](docs/GEMINI.md)
- **Prøvet sådan:** på to måneders målinger fra udviklerens eget anlæg (to Deye-invertere), med og uden indlagte fejl, på simulerede anlæg og i en test-installation af
  Home Assistant. Ikke hos andre endnu. Den kan overse fejl og melde noget, der ikke er en
- **Wattlas kan bruges uden solceller.** Slå *Jeg har ingen solceller (kun batteri)* til i opsætningen eller under Konfigurer → Forbindelser. Så kræves
  der ingen solprognose, planen følger elpriserne og husets forbrug, og sol bliver ikke vist på siderne. Har du en solprognose, er intet ændret
  - Inverteren skal stadig have en måling af sol, der viser 0 W. Prøvet i tests og på en simuleret inverter, ikke på et rigtigt anlæg uden solceller
- **Batterihistorik i 3D på Anlægstjek.** De sidste 7, 14 eller 30 dage time for time som 3D-landskab, døgnkurver eller varmekort. Træk for at dreje, og tryk
  eller peg på en time for at se tallet
  - Fladen går præcis gennem hver times måling. Timer uden måling er tomme og bliver ikke gættet
  - Du kan også vælge sol, husforbrug, elbil, fleksible forbrugere, elnet eller elpris. Elbil og forbrugere vises kun, hvis de er sat op
  - Kan telefonen eller browseren ikke vise 3D, bruges varmekortet. Prøvet i Chrome på en pc og i telefon- og tabletstørrelse, ikke på en rigtig telefon endnu
- **Forslag i ugerapporten.** Har Wattlas regnet sig frem til noget, du selv kan gøre, står der nu ét forslag i ugerapporten søndag aften, højst hver 28. dag
  for det samme. Det kræver ingen AI. Slå det fra med *Forslag i ugerapporten* under Wattlas Styring → Overvågning
- **Ny advarsel: *Batteriet får for lidt strøm*.** Hver morgen kl. 08:15 ser Wattlas på, om batteriet fik den strøm, det plejer:
  - Har det i nat fået under halvdelen af det, planen fra aftenen før sagde?
  - Nåede det sidste døgn et meget lavere niveau, end det plejer, selv om forskellen på elpriserne gjorde det værd at lade? Én
    dag er for det meste vejret og står kun på Anlægstjek. Sker det igen, kommer advarslen. Var planens
    batteri nok til de dyre timer, var det lave niveau meningen, og så kommer den først efter fire dage i træk

  Dage med advarsel tæller ikke med som normale, så en fejl ikke selv bliver det normale. Advarslen står, til batteriet er ladet normalt i to dage.
  Har du sat *Højeste batteriniveau* ned, er det dér, der måles fra

  De andre advarsler ser på øjeblikket. De kunne ikke se fejlen i ladekurven, der blev rettet i 1.1.10, for Wattlas fulgte sin plan – det var planen,
  der var for lav. Regnet bagud på udviklerens anlæg advarer den om morgenen den 15. og 16/12 (fejlen varede fra 13. til 15/12) og ingen af de
  18 morgener før, hvor der var målinger nok. Det er kun en besked: den ændrer intet i styringen. Den siger intet, når styringen er slået fra, i skygge, i ferie, eller hvis du selv har
  styret batteriet (tilsidesættelse eller tidsregel)
- **Growatt (GEN4 og SPH): et stop sendes, også når Home Assistant viser, at der allerede er stoppet.** Samme slags rettelse som Deye fik i 1.1.10. Wattlas
  husker sin egen seneste ordre i 10 minutter, og nødstoppet sender altid sine kald første gang. solax_modbus læser normalt hvert 15. sekund, så
  tidsrummet er kort, men ældre versioner (til og med 2026.06) kan vise en gammel værdi lige efter en ordre. Kun prøvet mod en simuleret inverter, ikke på en rigtig Growatt
  - På SolaX, Sofar og Solis gælder nødstoppets første kald også grænsen for eksport
- **Growatt: trefaset SPH med VPP (fx SPH 10000TL3 BH-UP) kan bruges med Growatt-kanalen – eksperimentel.** solax_modbus har andre navne til husets og
  nettets effekt på den type, så Wattlas kunne ikke læse dem før. Nu findes de selv. Mangler inverterens loft i kW for ladning fra nettet, regnes procenten
  af mindst 10 kW, så der aldrig lades eller sælges mere, end Wattlas beder om – en mindre inverter gør det så langsommere. Bygget efter solax_modbus 2026.11.04;
  2026.12.01 mangler *VPP Allow AC charging* på den type, og så kan kanalen ikke bruges. Kun prøvet mod en simuleret inverter
- **Growatt: *VPP Time* skrives igen, lige efter fjernstyringen er slået til**, så ladning og salg også starter med det samme på en inverter, der først
  regner tiden derfra
- **Growatt: du behøver ikke omdøbe VPP-entiteterne.** Nogle får et ekstra `inverter_` i navnet på de otte entiteter, Wattlas skriver til. Nu findes de selv,
  når de hører til samme forbindelse som batteriets SOC
- **Salg fra batteriet startes ikke, når det ikke kan lykkes.** Huset tager sin del af batteriets effekt først. Var *maks. eksport* sat lavere end husets
  forbrug + 600 W, blev der alligevel prøvet, og huset købte strøm i op til 2 minutter pr. forsøg. Gælder alle invertere, der kan sælge fra batteriet. På
  Growatt er *maks. afladeeffekt* stadig nødt til at passe med inverterens størrelse. Kun prøvet mod simulerede invertere
- **I skygge er *Styrekanal til inverteren* orange i stedet for rød** på Overvågning. Wattlas skriver intet i skygge, men det skal være i orden, når Wattlas skal styre.
  Den sender heller ingen besked i skygge. Er den stadig ikke klar, når du slår skygge fra, kommer beskeden
- **Easee-lader: prøven kunne sige *Strøm ✗* og *Stop ✗*.** Wattlas satte først grænsen til 6 A og sendte så *genoptag*. Ifølge Easee nulstiller *genoptag*
  grænsen, så laderen kunne gå op på fuld strøm. Nu starter Wattlas kun med grænsen
  - Prøven starter en Easee på 8 A og går ned til 6, fordi den kan være længe om at starte på 6 A
  - Viser Home Assistant allerede det tal, Wattlas sender, fejler Easee-integrationen. Det tæller ikke længere som en fejl fra laderen
  - Easee glemmer grænsen på 0 A, når stikket tages ud. Havde Wattlas stoppet den, sendes stoppet nu igen, når stikket sættes i
  - Easee, OCPP og en lader, der kun har et tal til strømmen, bliver ikke længere godkendt, hvis Wattlas ikke kunne se, at strømmen fulgte med. Det er det
    eneste, de kan styres med. En lader, der allerede er valgt, er ikke berørt
  - For alle ladere: kommer huset over hovedsikringen under prøven, stopper den stadig med det samme, men venter nu på, at målingen viser stoppet

  Kun prøvet mod en falsk Easee, der er lavet efter Easees beskrivelse – ikke på en rigtig
- **Elbil-lader: giv den fri lige efter en prøve, der ikke blev godkendt.** En lader, der kun kan stoppes med 0 A (fx Easee og OCPP), står stoppet efter prøven.
  Blev prøven ikke godkendt, kunne den kun gives fri i laderens egen app. Nu spørger Wattlas, om du vil give den fri eller lade den stå – det sker aldrig af sig selv,
  og kun når laderen måles til ikke at trække strøm
  - Kunne Wattlas ikke se, at laderen stoppede, står det nu tydeligt, at du selv skal se efter. Før stod der *Intet er ændret*
- **Tryk på en cirkel på *Live*.** Sol, elnet, hus, batteri, elbil og inverteren åbner en boks med tallet lige nu, en graf for døgn, uge, måned eller år og
  de vigtigste tal. Elbilen har sin egen, når den er sat op
- **Nye sider vises med det samme efter en opdatering.** Stod Home Assistant åben på telefonen eller i browseren, blev Wattlas ved med at vise det gamle
  kort, og nye faner manglede uden besked. Nu henter siden selv det kort, der hører til den installerede version

## 1.1.10 – når Home Assistant viser en gammel værdi fra inverteren
- **Batteriet blev kun ladet langsomt fra nettet, fordi ladekurven havde lært 0 W (fejl siden 1.1.5 ved næsten fuldt batteri, siden 1.1.6 i hele SOC-området).** Home Assistant kan i op til fem
  minutter vise, at netladningen er slået til, mens inverteren står på fra (set på en Deye over Solarman, som kun læser indstillingerne
  hvert 5. minut). Wattlas målte 0 W, troede, det var batteriets grænse, og planlagde derefter med højst 500 W fra det batteriniveau og op.
  På udviklerens anlæg nåede batteriet 39–43 % i stedet for 99 %, og det ville have holdt sig selv i live, til målingerne var 14 dage gamle. Nu:
  - tæller det kun som en måling, når batteriet faktisk lader (mindst 150 W). De forkerte målinger, der allerede er gemt, bruges ikke mere
  - skal der 10 målinger til pr. SOC-bånd (før 6)
  - regnes et SOC-bånd mindst så højt som det højeste bånd over det. Et for lavt tal kan så ikke trække resten ned. Tager batteriet virkelig
    mindre lavt nede (fx når det er koldt), regner planen dér som uden kurve
- **Stop og tilbagelevering på Deye og SunMate stoler ikke længere på en gammel værdi (fejl fra før).** Viste Home Assistant netladningen som
  slået fra, mens inverteren stadig ladede, sendte Wattlas ikke noget "fra". Slog man styringen fra i de minutter, kunne inverteren blive ved
  med at lade fra nettet med ens egen ladestrøm, uden at Wattlas sagde det. Wattlas husker nu sin egen seneste ordre i 10 minutter. Siger den
  noget andet end Home Assistant, skrives der igen – én gang, ikke i hver runde. Det gælder netladning, ladestrøm, programmer og solsalg
- **Dine egne værdier bliver ikke byttet om med Wattlas' (fejl i 1.1.9).** Slog man styringen fra og til igen inden for få minutter, kunne en
  gammel værdi få Wattlas til at huske sine egne tal som dine. Det, du selv ændrer mere end et minut efter, at
  styringen blev slået fra, huskes stadig. Viser Home Assistant netladningen som slået fra, huskes den aldrig som tændt
- **Nødstoppet** sender netladning fra og programmernes tal første gang, også når Home Assistant viser, at de står rigtigt. Har reguleringen stået
  stille i 3 minutter, og svarer inverteren ikke på alt, siger beskeden det nu, og Wattlas prøver igen hvert minut
- **Varmt vand med valgliste:** viser listen allerede det gamle valg, når et boost slutter, sendes det alligevel én gang (også ved fjernelse og i nødstoppet)
- **EMHASS: *Optimal (Incumbent)* godtages som en plan.** EMHASS melder det, når den når sin tidsgrænse med en plan, der overholder alle grænser,
  men ikke er bevist billigst. Før blev den afvist, og den forrige plan kørte videre. *Optimal (Relaxed)*, hvor EMHASS har droppet grænser,
  afvises stadig
- **Pris og batteriniveau:** i en halvtime, hvor batteriet og elnettet deles om huset, er nettets andel nu grå. Før var den lilla som
  *Lader fra net*, så det lignede en opladning i den dyre tid
- Prøvet på en rigtig Deye (Solarman): den rettede ladekurve i planen, og styringen slået fra og til, mens der ikke blev ladet fra nettet.
  Resten – også at stoppe midt i en netladning, hvor Home Assistant viser en gammel værdi – er kun prøvet i test med en simuleret inverter

## 1.1.9 – dine egne værdier tilbage, Growatt med solax_modbus 2026.12.01
- **Deye (alle tre slags) og SunMate: dine egne værdier i inverteren huskes og sættes tilbage.** Før skrev Wattlas selvforbrugets værdier
  (reserven og afladegrænsen) i alle seks programmer og slog solsalget til, når styringen blev slået fra. Nu huskes netladningen i hvert
  program (også et ladevalg med generator), netladestrømmen, programmernes SOC og effekt og solsalget, når Wattlas overtager, og de skrives
  tilbage, når styringen slås fra, ved skift til skygge og af nødstoppet. Værdierne glemmes først, når alle står, som du havde dem. Kan én
  værdi ikke læses, overtager Wattlas ikke og skriver intet i inverteren (opstartsfejl, nyt forsøg). Har Wattlas allerede overtaget fra en
  ældre version, er intet husket – så er alt som før, til næste overtagelse
- **Growatt: din egen *VPP Allow AC charging* tilbage.** Wattlas slår den til for at lade fra nettet; nu sættes den tilbage til *Disabled*,
  når Wattlas holder op med at styre (også nødstoppet). Står den på *Enabled*, røres den ikke; kan den ikke læses, lades der ikke fra nettet
- **Growatt: solax_modbus 2026.12.01.** VPP-entiteterne fik nye nøgler, så de efter en opdatering ofte hedder noget andet (fx `..._2`).
  Wattlas finder dem nu i samme forbindelse som batteriets SOC og bruger de gamle, så længe de lever (også batterisalgets tjek af
  nødstoppets plan). Ikke prøvet på en rigtig Growatt
- **Sonnen: også manual mode huskes.** Stod batteriet i manual mode, da Wattlas overtog, fik det selvforbrug tilbage. Nu får det manual
  mode tilbage (setpointene ryddes). En ukendt tilstand giver stadig selvforbrug
- **Sofar: kilden til fortegnet står nu i docs** (solax_modbus' egen vejledning) i stedet for "antaget"

## 1.1.8 – en gammel EMHASS-hjælper overskriver ikke en ny nøgle
- **EMHASS-nøglen fra en meget gammel opsætning overskriver ikke længere en ny nøgle efter en genstart.** Opdaterer man fra 0.4.1
  eller ældre, og de gamle pakker bliver liggende, kunne hjælperens gamle nøgle efter en genstart erstatte den, man havde tastet i
  *Konfigurer* (planen fejlede så, og Wattlas kørte selvforbrug). Nu huskes et fingeraftryk af hjælperens værdi – aldrig værdien selv –
  og hjælperen bruges kun igen, når den er ændret

## 1.1.7 – configuration.yaml røres ikke, plan-sensorer som entiteter, temperatur ved batteriet
- **Temperatur ved batteriet (ny, valgfri – kun overvågning).** Vælg en temperaturføler, der står ved batteriet (fx i et udhus eller teknikrum), under
  *Konfigurer → Forbindelser*. Står batteriet koldt, kan dets BMS skrue ned for eller stoppe opladningen, før batteriets egen temperatur
  siger noget. Under 5 °C i 30 minutter giver advarslen *Koldt ved batteriet* under Overvågning (og en besked som de andre advarsler);
  temperaturen vises ved batteriet på *Live*. Wattlas styrer intet efter den. Uden valgt føler er alt som før
- **Wattlas retter ikke længere i configuration.yaml.** Før fjernede opdateringen selv den gamle `packages:`-linje, som en ældre version
  havde lagt. Nu står linjen urørt, og en reparation viser den (med linjenummer), så du selv kan slette den og genstarte. Den tomme mappe
  *packages* bliver også stående. Beskeden forsvinder, når linjen er væk
- **EMHASS-nøglen skrives aldrig mere i en hjælper.** Konfigurer skrev en ny nøgle tilbage i den gamle `input_text.wattlas_emhass_noegle`, når den fandtes (fra 0.4.1 og ældre) – så kunne den læses som tilstand. Nu står nøglen kun i integrationens opsætning
- **Den lette hjernes plan er nu rigtige sensorer.** `sensor.p_batt_forecast`, `soc_batt_forecast`, `optim_status` og de andre (også `hh_*`,
  `skaansom_*` og de udskydelige laster) er Wattlas' egne entiteter i registret: de kan få et andet visningsnavn og område. Wattlas
  læser dem under deres faste navne, så omdøbes entity_id, eller slås en fra, godkendes planen ikke (Wattlas falder tilbage på den seneste
  godkendte plan og derefter selvforbrug) – dit valg i registret bevares. Navne, tilstande og egenskaber
  er de samme som før – kun prisernes `device_class: monetary` er udeladt (Home Assistant tillader den ikke sammen med `state_class:
  measurement`, som statistikken bruger). Bruger du EMHASS, er alt som før: EMHASS udgiver selv sensorerne, og Wattlas' fjernes. Skift af hjerne under *Konfigurer* regner en ny plan med det samme. Plan-sensorer, der ikke bruges mere (en fjernet forbruger, skånsom ladning slået fra), fjernes igen, så de ikke står som utilgængelige

## 1.1.6 – ladekurve i hele SOC-området, skygge uden klar styrekanal
- **Ladekurven lærer nu i hele SOC-området, ikke kun over 85 %.** Nogle batterier skruer ladestrømmen ned langt før toppen (målt hos
  udvikleren: 152 A ≈ 8,3 kW fra ca. 33 %, hvor planen regnede med 14 kW). Planen nåede så ikke sit mål i den billige tid og måtte lade
  videre i en dyrere time. Nu lærer Wattlas grænsen i bånd á 10 % (finere over 80 %) og regner planen, *fuld kl.* og fuldladningens start
  med den. Allerede lærte målinger over 85 % beholdes. Uden målinger regner planen som før, og kurven gør aldrig en grænse højere.
- **Skygge laver og viser planen, også når styrekanalen ikke er klar.** Før ventede opstarten på inverterkontakten (fx Growatts *VPP
  Status* = Enabled), før den første plan blev bestilt – så skygge viste "Plan: Ingen" og "Afventer automatisk genoptagelse", indtil
  styringen var sat helt op. Nu kræver skygge kun friske målinger og en færdig opsætning. Intet skrives til inverteren i skygge (som før).
  Slås skygge fra, kræves styrekanalen igen, før Wattlas overtager. Beskederne i skygge siger nu, at intet er skrevet, i stedet for
  "Netopladning er forsøgt stoppet"

## 1.1.5 – ladekurve, én importgrænse, skånsom ladning, vagt mod frossen fasemåler
- **Skånsom ladning (ny, slået fra som standard).** Planen lader fra nettet med fuld kraft, hvis én halv time er billigst. Med
  *Skånsom ladning* sat (W) regnes planen én gang til med ladeeffekten begrænset, og den bruges kun, når den aldrig har mindre i batteriet,
  før batteriet aflader eller sælger, når samme højeste og slut-niveau (± 0,5 %) og højst koster 1 kr. mere over planen. Ellers bruges planen
  med fuld kraft – også når den ekstra beregning fejler. Den ekstra beregning sker kun, når planen ellers lader fra nettet hårdere end
  grænsen, og en afvist plan regnes ikke igen i samme halve time. Reguleringen og alle grænser er uændrede; solen lader som før. Valget står
  på den gemte plan (`skaansom`). Med den lette hjerne vælges planen med fuld kraft oftere: dens SOC-trin følger ladeeffekten og giver små
  forskelle mellem de to planer
- **Salg fra batteriet på SolaX, Sofar, Solis og Huawei (også med EMMA) – eksperimentel, slået fra som standard, ikke prøvet på rigtige
  invertere.** Samme mønster og samme vagter som Growatt: Wattlas' eget valg `select.wattlas_<kanal>_salg`, som kanalen oversætter til
  *Enabled Battery Control* med negativ effekt (SolaX), Passive Mode med batteriet låst på −effekten (Sofar), *Battery Charge* med negativ
  effekt og planens mål som SOC-bund (Solis) eller en tvungen afladning i 10 minutter ad gangen (Huawei). Effekten er batteriets afladning,
  rettet efter den målte eksport; hvert salg bekræftes på målt eksport, stoppes straks ved negativ pris, mål, reserve, hovedsikring og
  ukendte tal og skrues ned ved fase- og eksportloft. Alle fire har en nedtælling i inverteren, og nødstoppet stopper salget, også når
  Wattlas ikke kan indlæses. Netladningens "fra" stopper ikke længere et salg på Solis og Huawei (det ville ske hver runde). Nødstoppets "fri"
  på Sofar sendes også, når kun det største af de tre tal er forkert
- **SolaX: under salg sættes *Remotecontrol Duration* til 20 s** (så længe SolaX selv holder hver kommando – et lokalt tal i solax_modbus,
  der kan stå på op til 8 timer). Uden tallet (ældre solax_modbus) sælges der ikke. Kendt: tallet bliver stående på 20 s efter salget
  (også når Wattlas fjernes) – din egen værdi sættes ikke tilbage endnu. 20 s er solax_modbus' standard, og netladningen virker med det
- **Nødstoppets plan gemmes altid færdig på disken.** Fundet i testen med en simuleret Sofar: blev kanalens styring afbrudt (en ny
  udløsning) midt i gemningen, stod den nye plan kun i hukommelsen, og diskens plan manglede kanalens stop – så længe intet ændrede sig,
  blev den ikke gemt igen. Gælder alle kanaler med styring i Python (også Growatt, SPH, SPF og Sonnen) og var der før 1.1.5
- **Ingen salg fra batteriet på Deye parallel, SPF og Sonnen** (bevidst): slavens *Work mode* under et salg er ikke bekræftet, SPF er
  off-grid, og Sonnen har ingen nedtælling og en ikke-bekræftet eksport – se STYREKANALER.md
- **Et kald til EMHASS prøves én gang til, når EMHASS har lukket forbindelsen.** Set i testen med EMHASS 0.20: et kald 2 sekunder
  efter det forrige fik en forbindelse, EMHASS allerede havde lukket, og nåede aldrig frem. Kun ved den fejl – ikke ved timeout
- **Planen kender batteriets ladekurve.** Batteriets BMS skruer selv ladestrømmen ned, når batteriet er næsten fuldt (målt hos udvikleren:
  planen bad om 8,7 kW ved 92 %, batteriet tog 4,9 kW). Planen regnede med fuld ladeeffekt helt op og nåede ikke sit mål i den billige tid.
  Nu lærer Wattlas den største ladeeffekt over 85 % (bånd ved 85, 90, 95 og 98 %) af sine egne målinger under netladning – kun når batteriet
  tog tydeligt mindre, end Wattlas bad om – og planen regner med den: den gemmer mere i batteriet før en kort billig periode eller lader
  over flere halve timer. Med EMHASS 0.20 (`battery_charge_power_derating`) og den lette hjerne; *fuld kl.* og den ugentlige fuldladnings
  start følger også kurven. Uden målinger (6 pr. bånd, højst 14 dage gamle) regner planen som før. Fejler beregningen med kurven (eller
  kender en ældre EMHASS ikke feltet), regnes planen igen uden. Kurven gør aldrig en grænse højere; reguleringen er uændret. Den kurve,
  planen brugte, står på `sensor.emhass_gemt_plan` (egenskaben `ladekurve`). Hvad-hvis med et andet batteri regner uden kurven
- **Én importgrænse for planen.** *Maks. køb fra elnettet* (appen, kW) og *planens importgrænse* (opsætningen, W) var to tal, og planen
  brugte det laveste – sat til 11 og 17 kW, købte planen højst 11 kW. Nu er det ét tal: `number.wattlas_maks_netimport_w` (W), som appen
  viser som *Maks. køb fra elnettet* (kW og A pr. fase) – og som ikke kan sættes over importloftet fra opsætningen. Ved opdateringen får den **den laveste af de to** (0 kW var "ingen ekstra grænse"
  og tæller ikke med); loggen skriver, hvad den blev. `number.wattlas_max_net_kw` er fjernet – læser dine egne automationer den, så brug
  `number.wattlas_maks_netimport_w` (W) i stedet. Hvad-hvis har stadig sit eget felt *Maks. fra elnettet* (kW), og *Brug disse
  indstillinger* sætter det i den ene grænse. Kaldes `wattlas.hvadhvis` uden feltet, bruges den ene grænse (før 11 kW)
- **Vagt mod en frossen fasemåler.** En måler, der fryser og bliver ved med at melde det samme tal, så frisk ud, og fasevagten regnede
  på det gamle tal. Nu: viser alle tre faser nøjagtig de samme tal i 15 minutter, mens Wattlas styrer strøm (netladning, salg, en
  forbruger eller elbilen), er fasemålingen ukendt – ingen netladning, intet salg fra batteriet, forbrugerne, laderen og varmtvandet
  stopper (som ved en manglende måling), og der kommer en besked (`binary_sensor.emhass_ui_fase_frossen`, også i *Wattlas problem*).
  Det holder, til et tal ændrer sig, og så kører alt som før. Uden styring meldes intet (målt hos udvikleren: faserne stod aldrig mere
  end 2½ minut stille, heller ikke ved få watt om natten), og 0 W på alle tre (ingen strømtænger) meldes ikke. En elmåler til
  faseværnet, der står stille under styring, giver advarslen *Elmåleren svarer ikke*
- **Netselskabet foreslås i opsætningen.** Kender Home Assistant allerede dine nettariffer – Energi Data Service med tariffer slået til
  (også dem, Wattlas beder dig slå fra under opsætningen) eller de tal, du selv har tastet – står netselskabet forvalgt, når dets
  *Nettarif C* i dag passer time for time, og kun når netop ét selskab passer (ellers intet forslag, som før). Det er kun et forslag:
  intet ændres hos dem, der allerede kører, før de selv vælger. Intet nyt sendes ud af huset – kun Energinets åbne liste hentes, nu for
  alle selskaber på én gang (ca. 0,7 MB), og kun når der er tariffer at sammenligne med
- **Kortet: husets kr/t er det, strømmen faktisk koster** (husets kontantpris, sol = 0 kr.). Mens der blev solgt, viste kortet før
  salgsprisen ("kunne være solgt"), så huset så dyrt ud, selv om solen dækkede det
- **Kortet: salget på strømlinjerne er nettets måling.** Batteriets del af salget vises først, solen resten, så linjen og cirklen viser
  samme tal (før kunne de afvige med et par hundrede watt)
- **Planens graf viser, når elnettet dækker en del af en halv time, hvor batteriet forsyner.** Rækker batteriet ikke til hele den dyre
  periode, køber planen en lille smule der, hvor det er billigst. Søjlen får en lilla top med nettets andel, og forklaringen siger hvor meget
  og hvornår

## 1.1.4 – nettet måles som summen af faserne, planen midt i en halv time
- **Nettet er summen af faserne, hvor faserne måles ved netforbindelsen.** Målt på en Deye via Solarman: i *Export First* melder
  inverterens *Grid Power* den interne strømtang – salget så ca. 1,4 kW for stort ud, og husets forbrug ca. 1,4 kW for lille (ca. 0,1 kW).
  Regnskabet, egetforbruget og salgets regulering byggede på det forkerte tal. Nu er nettet summen af de tre faser på Deye (Solarman,
  parallel, ESPHome), SunMate, Huawei (også EMMA), Sofar, SolaX og Solis, og husets forbrug rettes med samme forskel. Kanalens eget tal står i
  `net_kanal` på målekilden. Ikke på Growatt, Growatt SPH, SPF og Sonnen (deres fasetal er skøn eller husets forbrug). Er en fase ukendt, er
  alle tre 0, eller melder kanalen køb, og viser faserne tydeligt mindre (300 W + 10 %), bruges kanalens total som før. Deyes forbrugstæller
  (*forbrug i dag*) står stadig stille under salg – den er inverterens egen tæller
- **Planen midt i en halv time regner kun med den tid, der er tilbage.** EMHASS og den lette hjerne regner den igangværende halve time
  som en hel halv time fra det målte batteriniveau. Midt i en netladning viste planen derfor batteriet næsten fuldt ved halvtimens slutning og
  lagde ingen ladning i den næste (målt: med 5 min tilbage planlagde den 30 min ladning mere). Nu trækkes startniveauet tilbage med det,
  planen for den igangværende halve time flytter batteriet i den forløbne tid, så planens første række er det niveau, batteriet faktisk når.
  Gælder både ladning og salg; reguleringens grænser er uændrede

## 1.1.3 – Growatt SPH, salget fra batteriet starter med husforbrug og skrues ned, "Sidste uge"
- **Ny styrekanal: Growatt SPH (enfaset hybrid, eksperimentel).** Lokalt via solax_modbus. SPH har ingen nedtælling, så Wattlas bruger
  tidsvinduerne *Battery First Time 1* (netladning og "gem batteriet") og *Grid First Time 1* (salg fra batteriet) som korte vinduer
  (højst 1½ time, fornyet), der selv udløber. Registrene gemmes i inverterens hukommelse: der skrives kun ved forskel og højst 40 gange i
  døgnet. Dine egne rater og SOC-grænser huskes og gives tilbage. Kræver sensoren *RTC* (inverterens ur må højst gå 5 min forkert) og
  *Time 1–6* slået fra. **En ny opsætning med SPH starter i skygge** – intet skrives, før du selv slår skygge fra. Ikke prøvet på en rigtig SPH
- **Salg fra batteriet på Growatt (VPP) og Growatt SPH (eksperimentel, slået fra som standard).** Samme vagter som på Deye: bekræftet på
  målt eksport, straks ud ved salgspris ≤ 0, eksportloftet, fasegrænsen, import, målet eller reserven, og nødstoppet slår salget fra i
  inverteren. Growatt: negativ *VPP Power*; SPH: *Grid First* med planens mål som inverterens stop-SOC. Ikke målt på rigtige invertere
- **Salget fra batteriet starter rigtigt med husforbrug.** Deye bruger programmets effekt i Export First som afladningsloft (målt): eksporten
  er effekten minus huset. Før startede salget på planens eksport – med et hus på 2,3 kW og et planlagt salg på 0,9 kW købte nettet i stedet,
  og efter et minut stoppede Wattlas med reparationen *Salget fra batteriet startede ikke*. Nu starter effekten på planens eksport (ud over solen) plus
  husets målte forbrug (højst planens afladning, afladeeffekten og eksportloftet minus solen), rettes efter den målte eksport allerede i næste
  runde, og salget skal først være bekræftet efter 1½–2 minutter. Bruger huset selv planens afladning, forsøges der ikke (ingen reparation).
  Gælder alle kanaler med salg fra batteriet
- **Salget skrues ned ved fasegrænsen og eksportloftet i stedet for at stoppe; det stopper kun, hvis det ikke hjælper, eller hvis
  hovedsikringen nås.** Effekten sættes ned med det samme og holdes nede resten af halvtimen; er målingen ikke under grænsen inden 20 s, eller
  står effekten allerede på 600 W, stoppes der som før (og prøves først igen næste halve time)
- **Inverterens eget salgsloft (Deye via Solarman: *Max Sell Power*).** Wattlas' eksportloft regnes aldrig højere – i planen, den lette hjerne,
  reguleringen og salget. Er salg fra batteriet slået til, og er inverterens salgsloft over hovedsikringen (3 × A × 230 V), kommer der en
  reparation med et forslag – dør Home Assistant midt i et salg, er det det eneste loft. Wattlas ændrer ikke inverterens indstilling
- **Første plan efter en genstart med husets historik.** Kom planen, før husforbrugets historik var hentet, regnedes huset fladt (det
  nuværende forbrug). Nu regnes planen igen, når historikken kommer (højst én gang pr. start)
- **Egetforbrug af sol tæller ikke batteriets salg.** Strøm solgt fra batteriet talte som solstrøm sendt ud, så egetforbruget kunne vise 0 %
  efter et salg. Batteriets del af eksporten (mens Wattlas sælger fra batteriet) tælles nu for sig (`sensor.wattlas_total_batterisalg`,
  `sensor.wattlas_i_dag_batterisalg`) og trækkes fra. Uden salg som før; totalen gælder fra 1.1.3
- **"Sidste uge" på Økonomi.** Søndagens ugerapport gemmes (`sensor.wattlas_ugerapport`, også i Wattlas' eget lager) og vises øverst på
  fanen Økonomi, til næste søndag – også når beskeden på telefonen er swipet væk. I Home Assistants beskeder erstatter en ny ugerapport den
  forrige (fast id) i stedet for at hobe sig op. `wattlas.besked` har fået feltet `notification_id` til samme formål.

## 1.1.2 – "Sælg batteriet", besked efter en nedgradering, kontakterne i appen
- **"Sælg batteriet" som manuel tilsidesættelse og som regel (eksperimentel).** Under *Styring → Manuel tilsidesættelse* (30 min til midnat)
  og som regeltype (faste regler og engangsregler): sælg strøm fra batteriet ned til 50 %, 30 % eller reserven (det mål, du vælger – aldrig
  under reserven og aldrig under 20 %). Vises og gælder kun, når **Må sælge fra batteriet** er slået til, og inverteren kan sælge (Deye via
  Solarman eller ESPHome, SunMate) – ellers følger Wattlas planen, og appen siger hvorfor. Det er samme salg og samme sikringer som planens
  batterisalg: effekten er højst afladegrænsen og *maks. afladeeffekt*, salget stopper straks ved salgspris ≤ 0, ved målet eller reserven,
  ved eksportloftet, fasegrænsen eller import, og hvert salg bekræftes på den målte eksport. Fuldladning og elbilens
  *kun fra elnettet* går forud, stormvarslet går forud for en regel (en manuel tilsidesættelse går som altid forud for stormvarslet), og står batteriet under målet, holder en manuel *Sælg batteriet* det (intet salg, ingen opladning fra nettet), til den udløber.
  Kan der ikke sælges (fx negativ salgspris), forsyner batteriet huset ned til målet, som når planen sælger. Kan en manuel *Sælg batteriet*
  slet ikke gælde (fx *Må sælge fra batteriet* slået fra), sætter den hverken reglerne eller stormvarslet ud af kraft. Står batteriet
  under en *Sælg batteriet*-regels mål, gælder den næste regel i samme tidsrum; findes der ingen, holder reglen batteriet (intet salg,
  ingen opladning fra nettet), til dens tidsrum slutter – som den manuelle. Stormvarslet går stadig forud for reglen
- **Besked, når en manuel tilsidesættelse går forud for et stormvarsel.** Kommer der stormvarsel, mens en manuel tilsidesættelse gælder,
  får du én besked (*Seneste beskeder* og telefonen, hvis beskeder er slået til), så du selv kan stoppe den og lade batteriet fylde
- **Salget fra batteriet stopper også ved eksport over fasegrænsen** (før kun ved import på en fase – fx en enfaset inverter, der sælger
  8 kW). Det prøves først igen næste halve time. Gælder også planens salg fra batteriet (1.1.0 og 1.1.1)
- **Besked, der bliver stående, når styringen er slået fra efter en nedgradering.** Installerer Markedspladsen en ældre version, slår
  Wattlas styringen fra (som før). Nu står der også en gemt reparation og en linje i *Seneste beskeder*, også efter opdatering og
  genstart, til du selv slår *Wattlas styrer batteriet* til igen. Går du derefter tilbage til 1.1.1 eller ældre, kender den version ikke
  reparationen: den kan stå uden tekst og forsvinder først, når 1.1.2 eller nyere kører med styringen slået til
- **Kontakterne i appen skifter med det samme.** Appen tegner højst hvert 5. sekund; den første opdatering efter et klik var tit en anden
  entitets, så kontaktens egen ændring blev sprunget over, og knappen så ud som før i op til ca. 10 sekunder. Nu vises hver opdatering i
  5 sekunder efter et klik (kontakter, +/−, laderens valg), og et felt, der havde fokus, slippes
- **Nødstoppet på SunMate med salg fra batteriet.** Kan resten af Wattlas ikke indlæses, og skal nødstoppet regne sin plan forfra, sætter
  det nu også tallet (*workmode*) tilbage først: indstillingen og Wattlas' eget salg læses fra det gemte. Før kunne programmerne få de
  normale værdier, mens inverteren stod i 0. Deye via Solarman og ESPHome var ikke berørt
- **Stormvarslet i appen** siger nu, at din manuelle tilsidesættelse går forud, i stedet for at love et fuldt batteri
- **Engangsregel uden "fra":** appen advarer nu om, at reglen aldrig gælder
- **Engangsreglens tider er husets tid** (som feriens), også når du åbner appen fra en anden tidszone – før var det enhedens klokkeslæt
- Dokumentationen: på SunMate gælder vagten mod en 0, du selv sætter, kun mens *Må sælge fra batteriet* er slået til (SIKKERHED,
  STYREKANALER); BRUG nævner, at batteriet forsyner huset ned til målet, når der ikke kan sælges
- **Elmåleren som netmåling (eksperimentel, slået fra som standard).** Under *Konfigurer → Elnet og sikringer* kan du vælge en elmålers køb
  og salg (W eller kW) – fx en AMS-læser (Pow-K på Kamstrup, en anden model på Aidon) over MQTT. Så bruger Wattlas elmåleren i stedet for
  inverterens egen måling af nettet: importloftet, bekræftelsen af salg fra batteriet, økonomien og historikken. Er den gammel (90 s uden nyt
  tal – køb og salg hver for sig, når de er over 0), ukendt, eller viser den tydeligt mindre køb end inverteren, bruges inverterens som før, og *Elmåleren svarer ikke* kommer efter 2 min.
  Fasetal og husforbrug er stadig inverterens, og inverteren regulerer stadig på sin egen strømtang. Vælger du kun salget, beder
  opsætningen også om købet. Ikke prøvet med en rigtig AMS-læser
- **Dagens sparemål regner inverterens eget forbrug med.** Planen kender ikke inverterens og batteriets tab (typisk 3–4 kWh i døgnet),
  så målet var for højt, og "sparet" nåede det sjældent. Nu trækkes det målte tab fra (median af de seneste 7 hele dage i dagsloggen,
  højst 20 % af husets forbrug; under 3 dage = intet fradrag). Tallet står som `inverter_tab_kwh` på `sensor.wattlas_sparemaal_i_dag`
- **Efter en gennemgang af hele koden (6/12):**
  - **Growatt SPF:** laderen tændes først, når inverteren selv melder den bedte net-ladestrøm (eller en lavere) – taber Solar Assistant
    strøm-ordren, startede ladningen før på inverterens egen, højere strøm. Og genstartes Home Assistant under en netladning, sendes
    "Solar only" til laderen først (bedste forsøg)
  - **SonnenBatterie:** netladning startes ikke, før Wattlas har registreret, at den styrer batteriet (ellers kunne nødstoppet ikke give
    det tilbage, og din egen driftstilstand kunne blive glemt). Og et stop sætter altid driftstilstanden tilbage, også når et af kaldene fejler
  - **Elmåler ved hovedsikringen:** kan én af de valgte faser ikke læses, vogtes de andre stadig (før faldt hele værnet ud). Beskeden om
    måleren kommer som før
  - **Deye i parallel:** slavens batterieffekt skal være meldt inden for 90 sekunder, ellers bruges målingerne ikke (en slave, der var gået
    i stå, stod før med sit sidste tal)
  - **En manuel tilsidesættelse gælder højst 24 timer – også når udløbet sættes direkte på entiteten** (`datetime.wattlas_tilsidesaet_til`):
    ligger det længere ude, stoppes tilsidesættelsen med en linje i logbogen. Brug knapperne i appen eller tjenesten `wattlas.tilsidesaet`
  - **Indstillingerne gemmes inden for et minut, også mens bilen lader eller en fleksibel forbruger kører** (en tæller, der skiftede hvert
    halve minut, udskød før skrivningen – efter et strømsvigt kunne en ændring være op til et kvarter gammel)
  - **Varmt vand:** fjernes, deaktiveres eller nedgraderes Wattlas under en boost, sættes valglisten tilbage, også når boost-valget er
    skrevet uden beholderens bløde bindestreg
  - **Fjernelse:** en deaktiveret Wattlas, der slettes efter en genstart, beholder advarslen "tjek inverteren", hvis inverteren ikke svarede
    ved deaktiveringen. Og fjernelsen giver sin kvittering, også når `configuration.yaml` ikke kan læses
  - Reparationen "der er hentet en ældre Wattlas" forsvinder, når den kørende version er hentet igen
  - En AC-koblet inverter 2, der melder i kW, regnes om til W
  - Den lette hjerne planlægger ikke et salg fra batteriet, som batteriets mindste niveau klipper ned under 600 W
  - Dokumentationen: SonnenBatterie (ingen filer, ingen REST-sensorer), tællerne er Wattlas' egne, nedtællingen gælder kun fjernstyringen,
    en regel hen over midnat følger dagen efter midnat
  - **Elbil-lader og salg fra batteriet – nyt valg på fanen Elbil: *Ved salg fra batteriet*.** Under et salg viser husets måling næsten
    intet forbrug, så vagten *laderen ses ikke i husets måling* kunne stoppe bilen efter et minut og kræve en ny prøve af laderen.
    **Bilen går forud** (standard): lader bilen over 1 kW, holder salget pause, og et salg, der kører, stoppes straks. **Vagten venter
    under salg**: salget fortsætter, og den ene vagt tæller ikke, mens salget er bekræftet på den målte eksport (fasegrænsen, hovedsikringen og importloftet gælder
    stadig). Uden lader eller uden salg fra batteriet er intet ændret
  - **En lader, der er offline, holder ikke længere plads til bilen.** Kan laderens effekt ikke læses, og står den på 0 A, viger
    husbatteriets netladning ikke for den (før var der reserveret 11 kW, så netladningen tændte og slukkede). Fasegrænsen og importloftet
    måles som altid
  - **Deye i parallel og SonnenBatterie: én skæv måling slår ikke målingerne fra i et kvarter.** Et negativt husforbrug (omvendt
    strømtang) afviser stadig målingerne efter 2 minutter og holder dem ude i 15, men de 2 minutter starter først ved den anden negative
    måling i træk (ca. 10 sekunder senere end før; negative målinger, der aldrig kommer to i træk, afviser altså ikke længere målingerne).
    De øvrige kanaler er uændrede
- **Efter endnu en gennemgang (7/12):**
  - **Salg fra batteriet i solskin holder eksportloftet.** Solen kommer oven i batteriets salg, men programmets effekt kunne gå helt op til
    eksportloftet – så salget gik over loftet og ind og ud hvert 5.–6. minut. Nu er effekten højst eksportloftet minus den målte sol (og
    op til 300 W luft til en sol, der stiger), og er der ikke plads til 600 W, sælges der ikke. Springer solen alligevel (en sky-kant),
    stopper salget ved eksportloftet og prøves først igen næste halve time (som ved fasegrænsen). Gælder også planens salg fra batteriet
    (1.1.0 og 1.1.1) og *Sælg batteriet*
  - **Elmåleren som netmåling og salget fra batteriet:** eksportloftet, bekræftelsen af et stop og effekten bruger det største salg af
    elmålerens og inverterens tal, bekræftelsen af et start og import under salget det mindste. En elmåler, der viser for lidt salg (fx
    en forkert valgt sensor), kunne før melde et salg stoppet, der ikke var stoppet
  - **Elmåleren som netmåling og økonomien:** køb, som elmåleren ser ud over inverterens strømtang (fx en lader foran den), regnes nu
    også som husets forbrug. Før blev det trukket fra *sparet* og bogført i *sparet i alt* og tilbagebetalingen
  - **Dagens sparemål trækker ikke batteriets omformningstab fra to gange.** Planen regner allerede med 95 % virkningsgrad hver vej
    gennem batteriet; den del trækkes nu fra det målte tab pr. dag, før medianen tages (før kunne målet ligge 1–2 kWh for lavt pr. døgn
    ved stor brug af batteriet)
  - **Dagsloggen, reglerne og regnskabet glemmes ikke, når Wattlas har været væk i over 7 dage** (deaktiveret, eller kunne ikke starte).
    Home Assistant glemmer så den gemte tilstand – nu gemmes de også i Wattlas' eget lager, som indstillingerne. Dagens række ligger på
    disken inden for et minut (før: op til et kvarter)
  - **En *Sælg batteriet*-regel med et mål uden for 20–100 % gælder ikke.** Før blev 0 (et tomt felt i appen) til 20 % – den retning,
    der sælger mest – mens appen viste 80 %. Appen klemmer nu feltet til 20–100 (tomt = 80)
  - **Reglerne i appen:** *Gem regler* afvises med en besked, hvis en anden enhed har gemt imens, eller reglerne ikke er indlæst endnu
    (fx mens Home Assistant starter) – før kunne en anden enheds regler forsvinde. *Slet* og kontakten rammer den viste regel
  - **Hvad-hvis:** "Beregner …" låser kun knappen i 3 minutter (en beregning, der stoppede tidligt, eller en genstart låste den for altid).
    *Brug disse indstillinger* sammenligner med de tal, der gælder nu (før: dem, da fanen blev åbnet – en anden brug sendte intet)
  - **Kontakterne i appen** (styring, skygge, salg fra batteriet m.fl.) sender tænd eller sluk efter det, du sagde ja til – ikke "skift"
    (en anden enheds skift imens gav det modsatte). En rulleliste opdaterer resten af fanen med det samme
  - **Højeste batteriniveau** vises, som planen bruger det: 0 som 100 %, og under 50 % som 50 %
  - **Growatt SPF:** en net-ladestrøm, der melder "nan" eller "inf", er ukendt – før talte den som 0 A, og laderen kunne tændes
  - **Opsætningen** finder igen Energi Data Service, når prisfeltet er tomt (den ledte under et forkert navn), og afviser samme sensor
    som elmålerens køb og salg
  - "Mest sparet på en dag" viser "–" uden data (før minus en milliard kr. de første sekunder)

## 1.1.1 – salg fra batteriet også på Deye via ESPHome og SunMate (eksperimentel)
- **Deye via ESPHome: "Inverteren svarer ikke", selv om tallene kommer.** Forbindelsen fulgte kun *Running Status*, og Home Assistant
  gemmer ikke en uændret ESPHome-værdi igen (uden `force_update`), så "Normal" så død ud efter 5 minutter. Nu følger den målekildens
  livstegn (de hurtige målinger), som SunMate allerede gør (issue #5).
- **Salg fra batteriet på Deye via ESPHome (klatremis/esphome-for-deye) – eksperimentel, slået fra som standard.** Samme styring og
  samme sikringer som på Deye via Solarman (1.1.0), men gennem ESPHome-valget *Limit control mode* (`select.<prefix>_limit_control_mode`):
  *Selling first* i de halve timer, planen sælger, ellers din egen tilstand (*Zero export to CT* / *Zero export to load*). Det er det samme
  Deye-register (142) som Solarmans *Work mode*, som er målt på en rigtig Deye – men **ESPHome-skrivevejen er ikke prøvet på en rigtig
  inverter**, kun i test og i en simuleret ESPHome-Deye. Hvert salg og hvert stop bekræftes på den målte effekt; viser målingen intet salg,
  sættes tilstanden tilbage, og der kommer en reparation. ESPHome viser først et nyt valg, når registrene læses næste gang (klatremis: hvert
  15. sekund), så Wattlas venter op til 45 s på tilbagelæsningen. Nødstoppet (Home Assistant kører, Wattlas er død) bruger ESPHome's egne
  målinger (*Battery output power*, *Total Grid Power*). Sæt *Low Batt* i inverteren, før du slår det til – og meld gerne tilbage, hvordan
  det går. Indstillingen vises kun, når valget findes med *Selling first*. Deye via Solarman er uændret
- **Salg fra batteriet på SunMate Pulse – eksperimentel, slået fra som standard, tallene antaget.** SunMate Pulse har ingen valgliste, men tallet *workmode* (`number.<prefix>_workmode`); Wattlas antager, at det er Deyes register 142 som tal: **0 = Selling first** (salg), 1 = Zero export to load, **2 = Zero export to CT** (standard). Tallene er **antaget, ikke målt** – ingen
  har prøvet det på en rigtig inverter. Samme styring og samme sikringer som på Deye: arbejdstilstanden skrives som tal og læses tilbage
  (op til 45 s, som ESPHome), **hvert salg bekræftes på den målte eksport** (SunMates *battery output* og *grid out total power*), ellers
  sættes din tilstand tilbage, og du får en reparation; en 0, du selv har sat, behandles som din egen salgstilstand (programmerne 0 W).
  Din egen tilstand huskes som tallet (fx 2). Nødstoppet sætter tallet tilbage, før programmerne skrives. Indstillingen vises kun, når
  tallet findes, og 0 ligger mellem dets min og max. Wattlas skriver ikke SunMates *max sell power* – står den lavt eller på 0, begrænser
  eller stopper den salget. Deye via Solarman og ESPHome er uændret
- **Engangsregel** under *Regler*: **+ Engangsregel** gælder kun fra en dato og tid til en anden (fx tvangslad om 3 timer i 2 timer) og
  udløber af sig selv – bagefter gælder den aldrig mere, og den fjernes, næste gang reglerne gemmes. Samme regelformat og lager (to nye
  felter, start og slut); mangler eller er tidspunkterne ugyldige, gælder den aldrig. Den lægges øverst, så den går forud for de faste
  regler; en manuel tilsidesættelse går stadig forud for den, og sikkerhedsgrænserne gælder stadig
- Tekster i appen, planens logik og reparationerne nævner nu salgstilstanden for alle tre kanaler (Export First / Selling first / SunMate 0)

## 1.1.0 – salg fra batteriet (eksperimentel) og dagligt sparemål
- **Salg fra batteriet – eksperimentel, kun Deye via Solarman, slået fra som standard.** Ny indstilling *Må sælge fra batteriet*
  (`switch.wattlas_batterisalg`, under *Indstillinger til optimeringen*, avanceret). Slået til må planen (EMHASS og den lette hjerne) sælge
  fra batteriet, når det betaler sig, og Wattlas sætter i de halve timer inverterens arbejdstilstand til *Export First* med det aktive
  programs mål og effekt – og bagefter din egen tilstand tilbage. Målt på én rigtig Deye (nat, uden sol): Export First + programmets effekt
  sælger fra batteriet, og *Zero Export To CT* stoppede det inden for et minut. **Ikke målt:** at Deye selv stopper ved programmets SOC, at et
  program med 0 W ikke sælger, at dine andre tilstande også stopper det, og hvordan den opfører sig med sol. Sikringerne: alle seks programmer er sikre, før og mens der sælges (de andre 0 W); tilstanden skrives først
  ud – før noget program – i reguleringen, ved selvforbrug, nedlukning, genstart, fjernelse og i nødstoppet; salg og stop bekræftes på den
  målte effekt (ellers ud, reparation og nyt forsøg); straks ud ved salgspris ≤ 0, stoppet solsalg, SOC ved planens mål eller reserven,
  gamle data, skygge, eksportloftet, import eller fasegrænsen; 5 minutters pause mellem to salg. Derudover: mindst 600 W
  salg (så stoppet kan måles), netladningen fra før salget, et mislykket forsøg giver pause til næste halvtime og tre i træk resten af
  programperioden, stoppet bekræftes inden for 2 min (nye forsøg efter 5 og hvert 15. min), din tilstand glemmes, når salget er givet
  tilbage, og en Export First, der ikke er Wattlas' salg, får aldrig Wattlas' programværdier (alle 0 W + reparation – også i nødstoppet);
  står inverteren i en sådan Export First, får alle seks programmer 0 W inden for få sekunder (mens Wattlas styrer), og inverteren regnes
  først som givet tilbage, når programmerne har deres normale værdier igen (også efter en genstart). Batteriets MÅLTE afladning holdes
  under planens afladning og afladeeffekten, også hvis Deye læser effekten som eksport (så kommer huset oveni) – ellers ud.
  Husprognosen springer salgets halve timer over (husets måling viste ca. 50 W). *Planens logik* viser salget fra batteriet. Mens der sælges, tæller eksporten ikke som
  soloverskud for varmtvand og elbil-laderen (`switch.wattlas_batterisalg_aktiv`). **Restrisiko:** dør Home Assistant midt i et salg, sælger
  inverteren videre, til du selv stopper den – efter alt at dømme ned til programmets SOC, men det er ikke målt; i værste fald til
  inverterens egen bundgrænse (Deye: *Battery → Low Batt*). Sæt Low Batt, før du slår salget til (se SIKKERHED.md)
- **Dagligt sparemål ud fra planen:** målet for "Sparet i dag" (Live og Økonomi) er nu planens forventede besparelse for dagen – dagens priser,
  sol og forbrug fra planen kl. 23:50 aftenen før, regnet som besparelsen selv (forbruget uden anlæg minus nettets pris; netstrøm i
  batteriet hen over midnat er ikke med i målet), mindst 1 kr. Ny sensor
  `sensor.wattlas_sparemaal_i_dag`. Hver dags mål gemmes i dagsloggen, så ugen og *Resultater* viser det bagefter, og månedens mål er summen af
  dagene. Uden en plan for hele døgnet bruges det faste mål som før (investeringen tjent hjem på 15 år, fordelt efter årstid)
- **Salg på Økonomi:** regnskabet tæller nu salget til salgsprisen (ny sensor `sensor.wattlas_i_dag_solgt_kr`, `salg` i dagsloggen). Under
  besparelserne står en række for salget – i dag, ugen, måneden, året, i alt, gennemsnitlig salgspris og egetforbrug af sol (kr. og kWh) –
  og grafen *Salg de sidste 30 dage* viser kWh og kr. pr. dag. Kroner tælles fra opdateringen – ikke bagud; kWh findes fra dagsloggen
- **Hvad-hvis: "Må sælge fra batteriet"** – regn ud, om salg fra batteriet ville betale sig i dit hus (med dit batteri, eller et andet),
  med både EMHASS og Wattlas' lette hjerne (hvad-hvis med EMHASS er kun prøvet mod en falsk EMHASS; planen med salg er kørt mod en rigtig
  EMHASS 0.19). Styringen sælger kun fra batteriet, når *Må sælge fra batteriet* er slået til (se øverst). Den lette hjerne kunne
  sælge resten af et afladningstrin, også når det ikke betalte sig – nu sælger den kun bevidst, og strøm, der er tilbage, når planen
  slutter, regnes som værd den billigste købspris i planen efter tab og slid (ellers blev batteriet solgt ned til enhver positiv pris;
  ét meget billigt trin gør værdien lav). Hvad-hvis regner også den resterende strøm med, når planerne sammenlignes (gælder også
  EMHASS), og eksportloftet og negative salgspriser gælder også batteriets salg
- **Hvorfor sælger batteriet ikke?** *Planens logik* forklarer det nu med dagens tal: hvad en kWh sparer i huset mod hvad et salg giver
  efter tab og slid. FAQ'en har den lange forklaring
- **Ugegrafen** farver hver dag efter dens eget mål (før dagens mål for hele ugen)
- **Live:** sol-buerne går ikke længere hen over husets og elnettets priser, teksterne i flowet har en mørk kant, så linjerne ikke skærer dem
  over, og en animeret prik står ikke længere i flowets øverste hjørne
- **Varmt vand ved soloverskud:** to nye valg – *kun med fuldt batteri* og *i mindst N minutter* uafbrudt overskud (standard: som før) –
  og et boost-valg med blød bindestreg (fx myUplink) virker nu. En valgliste, der melder "unknown" (myUplink efter et udfald), sættes
  tilbage alligevel (før blev fx "Luxury" hængende) – også af nødstoppet. Efter et stop for plads hæves der først igen efter en halv time
- **Overvågning viser de seneste beskeder** (logbogens sidste 7 dage, op til 15, nyeste først), så du kan se, hvad der skete og hvornår –
  også styringens egne beskeder ("kan ikke stoppe salget", "Wattlas er stoppet"), og uden logbog den seneste
- **Planens logik** ligger nu på Wattlas lige efter Live; Wattlas Styring har Styring · Elbil · Regler · Overvågning · Teknik. Elbil-fanen
  vises kun på Styring
- **Kortene:** slut-SOC i Planens logik følger igen indstillingen (var altid 30 %), salg fra batteriet vises kun som salg med styringens
  regel (mindst 600 W ud over solen) og med egen farve, *Batteri → elnet* på Live, Styring siger "ikke givet tilbage endnu", når det er
  tilfældet, og Solprognosens "Næste dage" springer ikke i går over efter midnat. Den lette hjerne planlægger ikke salg under 600 W
- **Deye via ESPHome:** målekilden godtager ESPHome, så længe den nyeste af de hurtige målinger er højst 90 s gammel (som SunMate) – en
  flad CT eller spænding, som ESPHome ikke melder igen, skiftede før kilden mellem ESPHome og Ingen. Anbefalet: `force_update: true` på
  net-, last-, CT- og spændingsmålingerne (se STYREKANALER.md)
- **Rettet efter en gennemgang af 1.1.0:** nødstoppet stopper også en elbil-lader, hvis effekt meldes i kW (OCPP) eller med omvendt
  fortegn; en trefaset bil, der et øjeblik trækker en tredjedel, mens huset er skævt belastet, huskes ikke som enfaset (før stoppede
  vagten den for altid); husprognosen bruger ikke husets måling under et salg; Deyes produktion i alt er utilgængelig under opstart, til
  GEN-tælleren er klar (før kunne Historik få hele levetiden som én dags produktion); et tællerspring over 1000 kWh på én time tælles
  ikke; varmt vand tilbage fra "unknown" giver 10 minutters pause (ikke 3 timer); **install.sh** virker igen (afviste alle 1.x-udgaver);
  ingen ekstra genstart ved opdatering, når intet skulle flyttes
- **Rettet efter en gennemgang af hele koden (4/12):**
  - **Sikkerhed:** en planlagt genstart af Home Assistant slår netladningen fra først, når Wattlas styrer (før lod inverteren lade videre
    uden regulering under genstarten). Sonnen: styringen slået fra lige efter en netladnings-start sender nu altid din egen driftstilstand.
    Elbil-laderen: en lader, der ikke holdt grænsen, startes ikke igen efter en halv time; en prøve, der viser, at laderen ikke ses i husets
    måling, huskes – også efter en genstart; kan laderen ikke gives fri, prøves det igen (og ved deaktivering får du besked). Efter en
    ældre version er hentet, kan styringen ikke slås til igen, før den kørende version er hentet igen
  - **Nødstoppet** siger straks til, når resten af Wattlas ikke kan indlæses – også når inverteren ikke svarer, eller Wattlas ikke styrede
    – og nævner elbil-laderen. Fjernes eller deaktiveres Wattlas i den situation, kommer samme kvittering som ellers. Programtallene skrives
    kun, når de ikke allerede står i inverteren
  - **Elbil og netladning:** en bil, der kun lader på én fase, får hele pladsen på sin fase (før ca. 60 %), og vagten for "trak mere
    strøm" regner med én fase. Nødstoppet stopper også elbil-laderen, når resten af Wattlas ikke kan indlæses. En sky-lader (Easee,
    Zaptec …) beholder sin plads, mens den venter på at blive hævet. Netladestrømmen sænkes i hele 5 A, så den skrives sjældnere
  - **Historik:** produktionen tælles fra livstidstælleren (Deyes dagstal for PV og GEN nulstilles ikke samtidig ved midnat og blev talt
    dobbelt). Historikken mangler ikke længere dage, når appen har stået åben et døgn uden forbindelse
  - **Elpris med kvarterpriser:** "Din pris i dag" tæller timens strøm én gang (før fire), og "Lige nu" er kvarterets pris
  - **Mindre:** sparemålet tager ikke en last med, som den nyeste plan har taget ud; beskeden "regnet uden forbrugerne" forsvinder, når de
    er med igen; den lette hjerne bruger det, batteriet har, når det næsten rækker til importloftet; Planens logik regner med din reserve
    (også under 15 %); fanen Teknik vises kun for Deye og Sonnen; ferie-feltet og "Lige nu" bruger husets tid, også fra udlandet;
    driftsbeskeder når frem uden logbogen; store egenskaber (målekilde, dagslog, regnskab) skrives ikke længere i databasen

## 1.0.0 – Wattlas uden YAML i din config
- **Ingen YAML i din config:** Wattlas lægger ingen filer i `/config/packages` og tilføjer ingen `packages:`-linje længere – alt kører i
  integrationen. Ved opdateringen flyttes Wattlas' gamle pakker og dashboards til en backup-mappe (`/config/wattlas_backup_…`), og
  `packages:`-linjen fjernes kun, hvis Wattlas selv lagde den, og mappen er tom. **Opdatering fra en version med pakker kræver to genstarter:**
  til den anden genstart styrer de gamle scripts videre (ingen dobbelt styring); så overtager integrationen af sig selv
- **Kernens styring er integrationens:** startspærren (`binary_sensor.wattlas_konfigureret`, samme navn og historik), start, genoptag,
  selvforbrug, netladning fra, skrivningen til inverteren, hovedafbryderen, skygge-skiftet og oprydningen – samme forløb, tider og vagter.
  Scriptindpakningerne og automationerne, som punkterne nedenfor nævner (`script.emhass_test_helios`, `script.emhass_reguler`,
  `script.wattlas_besked`, `script.emhass_selvforbrug`, stop, tilbagelevering, nødstop og reguleringsvagten), findes ikke længere.
  **Kalder dine egne automationer dem**, så brug tjenesterne `wattlas.planlaeg`, `wattlas.reguler`, `wattlas.besked` og `wattlas.selvforbrug`.
  Nødstoppet og reguleringsvagten ligger i en lille del af integrationen, der virker, selv når resten ikke kan indlæses
- **Wattlas' driftsflag er integrationens egne** (værdierne flyttes med): `input_boolean.emhass_har_overtaget`, `_opstart_klar`,
  `_opstartsfejl` og `_plan_gyldig` → `switch.…`; planens tal, de bogførte besparelser, forbrugernes og laderens kørte timer/reserve,
  tilsidesættelsen og solsalgsstoppet → `number.`/`select.`/`datetime.`/`date.`/`text.` med samme navn efter punktummet
- **SunMate: rettet "inverteren er offline" og ingen plan** (issue #5): SunMate Pulse (ESPHome) melder kun en måling, når den ændrer sig, så
  en flad måling (fx en strømtang på ~0 W) og statussen "Normal" blev aldrig meldt igen. Nu er SunMates målinger friske, når den nyeste af
  dem er højst 90 s gammel, og inverteren er forbundet, når målingerne melder inden for 5 min. Står de alle stille, eller er én utilgængelig,
  bruges SunMate ikke – som før
- **Energi Data Service uden moms fanges** (issue #6): Wattlas skal have spotprisen inkl. moms. Er moms slået fra i Energi Data Service, bliver
  prisen ca. 20 % for lav, så opsætningen stopper med en forklaring, og en kørende Wattlas giver en reparation. Har du selv lagt en faktor på
  prisen (`sensor.energi_data_service|1.25`), er det i orden
- **Fjernelse og skift af inverter giver inverteren tilbage igen:** Home Assistant sletter opsætningen, før Wattlas får besked om fjernelsen,
  så Wattlas kunne ikke længere nå inverteren – en netladning kunne fortsætte, og beskeden kunne sige "sat til selvforbrug" uden at være det.
  Nu gives inverteren tilbage for alle kanaler, Wattlas venter (op til 4 min), til den viser det – også en træg inverter og kanalernes egen
  fjernstyring (fx Growatts VPP og din eksportgrænse) – og beskeden beder dig tjekke inverteren, hvis det ikke lykkedes
- **Nedgradering til en ældre version:** fjern Wattlas først (Indstillinger → Enheder og tjenester), og tilføj det igen efter
  nedgraderingen. Ellers kan den ældre versions startspærre få navnet `binary_sensor.wattlas_konfigureret_2`, og styringen starter ikke.
  Hentes en ældre version alligevel, lægger Wattlas ikke dens filer på plads, slår styringen fra og sætter inverteren til selvforbrug
  (en reparation beder dig tjekke inverteren og siger, hvad du skal gøre) – før kunne inverteren blive stående i Wattlas' sidste program uden styring
- **Mellem de to genstarter efter en opdatering fra en version med pakker:** de gamle pakker flyttes først, når Home Assistant lukker ned.
  Gemmer du et script eller en automation (eller genindlæser YAML) imens, styrer de gamle pakker videre – før kunne de forsvinde, så intet
  styrede eller vogtede inverteren til genstarten. Hovedafbryderen, skygge, grænserne og fjernelse af Wattlas virker nu også i vinduet
- **Sonnen og Growatt SPF gives tilbage, når Wattlas ikke kan indlæses:** nødstoppet sendte intet, fordi det kun kunne læse batteriet
  gennem Wattlas' egne sensorer – og meldte alligevel "givet tilbage" efter 10 minutter. Nu sendes din egen driftstilstand (Sonnen) eller
  dine egne tre indstillinger (SPF) direkte, højst 3 gange (hver ordre slider på inverteren), og beskeden beder dig kontrollere batteriet/inverteren
- **Growatt SPF: en netladning stoppes også, når SOC eller en anden måling ikke kan læses** – før blev laderen stående på
  "Solar and utility simultaneously", til batteriet var fuldt. Nu sendes "Solar only" (én skrivning)
- **Growatt SPF ved opdatering fra 0.8.0:** de gamle MQTT-sensorer kunne ikke flyttes til Wattlas, så målingerne manglede, og SPF'en blev
  hverken styret eller givet tilbage. Nu flyttes de (historikken følger med)
- **Elbil-laderen: prøven viser, at laderen sidder bag Wattlas' måler** (husets forbrug skal stige og falde med laderen). Før blev det kun
  gættet ud fra husets forbrug, så en lader uden for målingen kunne få laderens egen strøm lagt oven i pladsen på faserne – og
  hovedsikringen kunne bære hus + bil. **Har du en lader fra en tidligere version, lader Wattlas ikke bilen, før du har kørt prøven igen**
  (Konfigurer → *Elbil-lader*; en reparation siger det). Stop og *Slip laderen* virker som før. Har du en elmåler til faseværnet, bruger
  laderen den også: den kan kun give mindre plads
- **Elbil-laderen gemmes ikke med kun en start-knap:** kunne strømmen ikke bekræftes, blev strøm-tallet fjernet, og så kunne Wattlas ikke
  stoppe laderen igen (stop blev et tomt kald, der talte som udført). Nu kræves en kontakt eller både start- og stop-knap, og en lader,
  Wattlas ikke kan stoppe, startes aldrig
- **Elbil-laderen i skygge:** når Home Assistant lukkede, eller Wattlas blev genindlæst, sendte Wattlas stop til en lader, den ikke styrede,
  og gav den aldrig tilbage. Nu skriver skygge intet til laderen
- **Deaktiveres Wattlas, gives elbil-laderen tilbage** (som ved fjernelse): har Wattlas stoppet den, sættes din egen strøm tilbage – før
  stod den på 0 A, til Wattlas blev aktiveret igen
- **"Har overtaget" slukkes først, når selvforbruget er færdigt:** kom oprydningen (hvert minut) eller hovedafbryderen, mens et andet
  selvforbrug stadig skrev programmerne, blev flaget slukket alligevel – ved fjernelse eller skygge-skift kunne resten af tilbageleveringen
  så falde væk. Under nedlukningen slukkes det heller ikke (der sendes intet); oprydningen giver tilbage efter genstarten
- **Wattlas står ikke længere stille med styringen slået til:** efter et nødstop og en vellykket *Genindlæs* (eller hvis "har overtaget"
  blev slukket udefra) styrede Wattlas ikke igen før en genstart – uden besked. Nu genoptages styringen af sig selv inden for et minut
- **Ny installation: reserve og slut-SOC starter på 15 %** (som i 0.8.0 og vejledningen – ikke 5 %), og "sparet i alt" på 0 kr. (ikke
  −1.000.000 kr.). Har du allerede valgt tallene (også 5 %), beholdes de
- **Batteriet under 5 %:** ingen plan kunne godkendes, så Wattlas ladede ikke selv batteriet op igen (kun solen). Nu regnes planen fra 5 %
  (den kan kun holde eller lade batteriet), og Wattlas styrer videre
- **Pris-tjekket ved opstart ser på den pris, Wattlas bruger:** har du skiftet prissensor i *Konfigurer*, tjekkes den nye (før den fra
  opsætningen), og Nordpool i MWh eller Wh giver ikke længere en falsk reparation om Energi Data Service
- **Nødstoppet: en fleksibel forbruger eller varmtvandet, der ikke svarer lige efter genstarten, slukkes/sættes tilbage, så snart den svarer**
  (før blev et stik, der først kom op efter inverteren, stående tændt uden styring). Beskeden siger først "slukket", når det er sket
- **Huawei: salgsloftet sendes én gang ved nødstoppet**, ikke hvert minut, så længe Wattlas ikke kan indlæses – og et loft, du selv har sat
  i mellemtiden, overskrives ikke
- **Solsalg: fejler skrivningen (fx inverteren optaget), prøver Wattlas igen** – før blev salget stående til negativ pris resten af perioden
- **Huawei: Charge from grid slås kun fra, når Wattlas selv har tændt den** – i skygge, med styringen fra eller ved nødstoppet røres din
  egen natladning ikke
- **Huawei: stoppes netladningen, mens en ladeordre er på vej, sendes ordren ikke – eller den stoppes straks bagefter**
- **Fjernes Wattlas lige efter, at du har slået styringen fra, venter fjernelsen nu også på, at inverteren er sat til selvforbrug** – før
  kunne programmerne blive stående med netladning
- **Sofar: fjernelse giver ikke længere en falsk "tjek inverteren" efter 4 minutters venten** – Sofars egen timeout går tilbage, når Wattlas har sendt "fri"
- **Ny advarsel: "inverteren er ikke givet tilbage"**, når styringen er slået fra, men inverteren ikke tog imod (fx offline) – og ingen
  "Normal igen" for de andre advarsler imens
- **Deaktiveres Wattlas, mens inverteren ikke svarer, beder en reparation dig tjekke den**, og en deaktiveret Wattlas kan ikke slås til på
  hovedafbryderen (fra virker stadig) – aktivér Wattlas igen først
- **Nedgradering til en ældre version giver også elbil-laderen tilbage** (din egen strøm), som ved deaktivering
- **Deye, SunMate og Sonnen: "netladning til" skrives kun, når inverteren ikke allerede står der** – før hvert 30. sekund (hundredvis af
  unødige skrivninger pr. nat)
- **Nødstoppet (Deye-familien og SunMate) giver også solsalget tilbage**, hvis Wattlas havde stoppet det ved negativ pris
- **Nødstoppet (Growatt SPF) holder 5 sekunders pause mellem de tre ordrer**, så Solar Assistant ikke taber net-ladestrømmen
- **App'en, Live:** strømmen til og fra elnettet vises højst som det målte, og elnet og hus vises i kr/t (med kr/kWh under)
- **App'en, Solprognose:** dagens prognose er hele dagens solprognose – før var den produceret + resten af dagen og stod altid på 100 % om aftenen
- **App'en med Solcast:** "resten af dagen" og "i morgen" regnes af prognosens kurve – før blev effekten i watt vist som kWh
- **App'en, Live:** ved negativ pris står der fx "−0,20 kr/t" og ikke "+-0,20 kr/t"
- **App'en, Økonomi og Historik:** gamle dage hentes kun én gang; derefter hentes kun fra i går (før hele anlæggets levetid hvert 10. minut)
- **Indstillingerne overlever, at Wattlas har været slukket i over en uge:** grænser, tariffer, reserve, forbrugere og den bogførte besparelse gemmes også i Wattlas' eget lager (Home Assistant glemmer en gendannet værdi efter 7 dage). Lageret slettes, når Wattlas fjernes
- **Elbil-prøven siger, når laderen står stoppet på 0 A** (Easee, OCPP og et strøm-tal uden kontakt) og hvordan den gives fri – før stod der "Intet er ændret". Din strøm fra før prøven huskes, så *Slip laderen* sætter den tilbage; efter en godkendt prøve gives laderen fri i *Slip laderen*, efter en afvist aldrig af sig selv. Fjernes Wattlas efter en afvist prøve, får laderen din strøm tilbage
- **Elbil i tiden mellem de to genstarter efter en opdatering fra 0.8.0:** laderen læser tilstanden, "klar kl.", "100 % til næste tur" og skygge fra de gamle hjælpere, som det gamle kort skriver – og klokkeslæt, datoer og tidspunkter (fx ferie og "klar kl.") sendes videre til dem
- **Laderens integration nede:** advarslen "laderen tog ikke imod" logges ved 1., 3. og hver 360. fejl – ikke hvert 10. sekund (stop prøves stadig hvert trin)
- **Nedgradering lige før en genstart giver også elbil-laderen tilbage** (din egen strøm) – før kun, når nedgraderingen blev set, mens Home Assistant kørte
- **Fjernes Wattlas i skygge, skrives der intet til en lader, Wattlas ikke har rørt** (før fik en Easee 32 A og en OCPP-lader sin højeste strøm)
- **"Inverteren ikke givet tilbage"** tænder også `binary_sensor.wattlas_problem` og står under Overvågning i appen
- **Hvad-hvis med batteriet under 5 %** regner fra 5 % som den rigtige plan – før svarede EMHASS "fejl 400" ved "uden batteri" eller et andet batteri
- **Husprognosens historik** (husforbrug og udetemperatur) hentes hvert 5. minut lige før planen – ikke hvert 30. sekund (en tiendedel af databasens arbejde)

## 0.10.0 (ikke udgivet – mellemtrin på vejen til 1.0.0)
- **Elbil-laderen går ikke længere op lige efter et hul i målingerne:** manglede husets målinger et øjeblik, kunne laderens strøm stige på
  den første friske måling bagefter. Nu skal der igen være plads i et helt minut uden afbrydelse, før strømmen hæves (ned går det stadig straks)
- **Målekilden giver "ingen kilde", hvis et af inverterens tal ikke kan læses** (fx en sensor, der melder et uendeligt tal) – før blev alle
  målinger utilgængelige ad en omvej. Resultatet er det samme: Wattlas styrer ikke på data, den ikke kan læse
- **Reguleringen går straks i selvforbrug, hvis den ikke kan regne** (fx et uendeligt tal fra inverterens grænser) – før stod den stille, til
  vagten greb ind efter 3 minutter. Et uendeligt eller ugyldigt loft for ladestrømmen giver 0 A (ingen netladning)
- **Sidepanelerne *Wattlas* og *Wattlas Styring* er integrationens egne** (som HACS' eget panel) i stedet for dashboards i YAML.
  De ser ud som før. Har du selv rettet i Wattlas' dashboards, så kopiér dine ændringer, før du opdaterer: de gamle filer flyttes til backup
- **De fleksible forbrugeres indstillinger er integrationens egne entiteter** (før hjælpere i YAML). Dine værdier flyttes med af sig selv.
  **Navnene skifter**, så ret dine egne automationer, scripts og dashboards, hvis de bruger dem: `input_number.wattlas_forbrugerN_effekt`/`_timer`/`_faser`
  → `number.…`, `input_boolean.wattlas_forbrugerN_aktiv` → `switch.…`, `input_text.wattlas_forbrugerN_navn`/`_entitet` → `text.…` og
  `input_datetime.wattlas_forbrugerN_faerdig` → `time.…` (N = 1, 2, 3). Historikken for de gamle navne følger ikke med (HA kan ikke flytte
  den til et andet domæne), men den gamle historik bliver liggende, til recorderen rydder den. Indstillingerne findes, så længe Home Assistant
  kører – også hvis integrationen genindlæses – og fjernes først, når Wattlas er fjernet og inverteren givet tilbage
- **Flere indstillinger er integrationens egne** (samme flytning af værdierne): visning, beskeder, ferie/storm/ingen hjemme, varmt vand,
  elbil og lader samt kilderne. `input_boolean.` → `switch.`: `emhass_fuld_opladning`, `emhass_ui_push`, `emhass_ui_recovery`, `wattlas_avanceret`,
  `wattlas_elbil_hold`, `wattlas_ferie`, `wattlas_ingen_hjemme`, `wattlas_lader_tur`, `wattlas_storm`, `wattlas_varmtvand`. `input_number.` → `number.`:
  `solcelle_investering`, `wattlas_kulde_w_pr_grad`, `wattlas_lader_kwh`, `_maal`, `_maks_a`, `_sol_maal`, `_tilskud_w`, `wattlas_sol_forsigtig`,
  `wattlas_varmtvand_ekstra`. `input_text.` → `text.`: `wattlas_elbil_entitet`, `wattlas_varmtvand_entitet`, `_boost`, `wattlas_pris_entitet`,
  `wattlas_solcast_entiteter`, `wattlas_solprognose_entitet`, `wattlas_udetemperatur_entitet`, `wattlas_vejr_entitet`, `wattlas_workday_entitet`,
  `wattlas_besked_handling`. `input_datetime.wattlas_lader_klar` → `time.…` og `input_select.wattlas_lader_tilstand` → `select.…`
- **Batteri, net, grænser og tariffer er integrationens egne** (`input_number.wattlas_…` → `number.wattlas_…`): `batteri_kwh`, `maks_ladeeffekt_w`,
  `maks_afladeeffekt_w`, `maks_ladestroem_a`, `maks_afladestroem_a`, `maks_netladestroem_a`, `maks_netladeeffekt_w`, `fase_graense_a`, `sikring_a`,
  `import_graense_w`, `maks_netimport_w`, `maks_eksport_w`, `maks_soc`, `max_net_kw`, `reserve`, `slut_soc`, `slid`, `solcelle_slid`, `nettarif_lav`,
  `nettarif_hoej`, `nettarif_spids`, `elafgift`, `tillaeg`, `salg_nettarif` og `salg_gebyr`. **Bruger du tarifferne andre steder** (fx i en
  prisskabelon i Energi Data Service), så ret navnene – ellers bliver tallene 0. Startspærren og reguleringen bruger de nye navne
- **Solcelle-økonomien og overblikkets visning regnes af integrationen** (sparet, tilbagebetaling, selvforsyning, egetforbrug, planens alder,
  energi over reserven, aktiv periode, faseestimater, planens batterieffekt, købs- og salgspris), driftsbeskederne og problem-sensorerne
  og **nødstop-kæden** (friske målinger, plan i aktuel halvtime, data- og planfejl, batteriets lade-/afladegrænser) samt kilderne
  (spotpris, udetemperatur, arbejdsdag, Solcast-prognose), "problem" og styringens inddata (elbilens og forbrugernes effekt, "kun fra
  elnettet", tilsidesættelse, stoppet solsalg, fuldt batteri), planens gyldighed, de fleksible forbrugeres fasevagter, den aktive regel, ferien, overblikkets prognoser (batteriet rækker til, billigste time), prisniveauet, EMHASS' planarkiv og seneste diagnose, batteriets energi uden SOC-ændring, stormvarslet, laderens seneste melding, husprognosens historik (før SQL mod databasen, nu recorderens statistik), besparelsesregnskabet (dagens regnskab og batteriets pulje følger med), dagsloggen (din historik og dine rekorder følger med), dagsplanen, skyggens log, lageret for dine tidsregler (reglerne følger med) og den gemte plan og planvalget (den seneste godkendte plan følger med) i stedet for skabeloner i
  YAML. Samme navne, enheder, forsinkelser og historik, og navne/områder, du selv har givet dem, følger med – du mærker ingen forskel. Fejlretningen er den samme: mangler en måling, er målingerne
  ikke friske, og styringen går i selvforbrug
- **Hovedafbryderen, skygge, ferie og anlæggets startdato er integrationens egne:** `input_boolean.emhass_styring_aktiv` → `switch.…`,
  `input_boolean.wattlas_skygge` → `switch.…`, `input_datetime.wattlas_ferie_fra`/`_til` → `datetime.…` (tilstanden vises i UTC; egenskaben
  `timestamp` er som før) og `input_datetime.solcelle_start_dato` → `date.…`. Dermed ligger ingen af dine indstillinger længere i YAML;
  Wattlas' egne driftsflag (fx "har overtaget") følger med, når den logik, der skriver dem, flyttes

- **Nødstop, når Wattlas' kode ikke kan indlæses** (fx en fejl efter en opdatering), mens Wattlas styrer: efter 90 sekunder sættes
  inverteren i selvforbrug og gives tilbage, de fleksible forbrugere, Wattlas styrer, slukkes, og varmtvandet sættes tilbage – som når
  styringen slås fra – og du får en besked. Wattlas husker selv navnene på kontakterne, din reserve og batteriets sidste kendte
  afladegrænse (`sensor.wattlas_styrede_kontakter`), så programmer, Wattlas havde sat på 0 W, ikke bliver stående sådan (batteriet holdt,
  og ved fuldt batteri lukkede Deye for solen). Det læres, når 0.10.0 har kørt én gang: fejler den allerede ved den allerførste opstart,
  gives inverteren tilbage med 15 % reserve og uden ny effekt, og forbrugerne slukkes ikke. Solsalg sættes ikke tilbage under et nødstop.
- **Planens bestilling er integrationens egen** (før `script.emhass_test_helios` i YAML, ca. 500 linjer): prognosen, husforbruget, de
  fleksible forbrugere og elbilen, stormen, genforsøgene, publiceringen og kontrollen regnes i Python og giver præcis samme bestilling
  til EMHASS som før. Scriptet findes stadig (som en indpakning), så dine automationer og hvad-hvis virker uændret.
- **De fleksible forbrugeres styring er integrationens egen** (før automationerne *følger planen*): tænd/sluk, fasevagten, pladsen til
  netladningen og de kørte timer regnes i Python, præcis som før – også forskudt, så højst én forbruger starter ad gangen. Er integrationen
  stoppet, slukker nødstoppet forbrugerne.
- **"Alle væk siden" (ferie/ingen hjemme) regnes af integrationen** (før en automation) – samme tidspunkt som før. Efter opdateringen
  fjernes de flyttede automationers gamle registreringer, så de ikke står som utilgængelige.
- **Driftsbeskederne sendes af integrationen** (før to automationer) – samme titler, tekster og "Normal igen" som før.
- **Gårsdagens besparelse bogføres af integrationen** (før en automation) – samme beløb og datovagt; en genstart bogfører aldrig to gange.
- **"Inverteren svarer ikke" sendes af integrationen** (før en automation) – samme 10 minutter, og "tilbage" kun efter et længere udfald.
- **Søndagens energirapport sendes af integrationen** (før en automation) – samme tekst.
- **Påmindelsen om nettarifferne sendes af integrationen** (før en automation) – samme dage og tekst.
- **"Batteriet sidst fuldt i 1 time" registreres af integrationen** (før en automation) – fuldladningen til cellebalancering følger samme dato.
- **Diagnose-loggen og loggen over ændrede batterigrænser skrives af integrationen** (før to automationer).
- **"Ny periode" for de fleksible forbrugere regnes af integrationen** (før tre automationer): de kørte timer nulstilles ved færdig-tidspunktet,
  én gang pr. periode. Ved den første start efter opdateringen regnes den seneste periode som nulstillet.
- **Bemærk:** de flyttede automationer kører nu, så længe Home Assistant kører – også hvis Wattlas' opsætning genindlæses eller slås fra (som
  automationerne før). Havde du selv slået en af dem fra (fx søndagens rapport), kører den igen efter opdateringen.
- **Wattlas' scripts er blevet til tjenester i integrationen** – samme trin og tekster som før: `wattlas.besked` (send en besked som Wattlas),
  `wattlas.testbesked`, `wattlas.diagnose`, `wattlas.hvadhvis`, `wattlas.tilsidesaet` og `wattlas.systemtest`. Kortene kalder tjenesterne.
  **Kalder dine egne automationer** `script.wattlas_tilsidesaet`, `script.wattlas_hvadhvis`, `script.wattlas_systemtest`,
  `script.emhass_diagnose_log` eller `script.emhass_ui_test_besked`, så skift til tjenesten med samme navn (samme felter).
  `script.emhass_ui_send_besked` (titel/besked/tag) har ingen tjeneste: brug `wattlas.besked` (title/message/data) – den skriver ikke
  *seneste besked* og logbogen. `script.wattlas_besked` findes stadig, til styringen er flyttet. Din modtager i *Send også beskeder til*
  bruges som før. Bevidste forskelle: en ukendt tilstand i `wattlas.tilsidesaet` afvises (før blev der skrevet "til …" i logbogen og
  reguleret); en modtager, der fejler eller ikke svarer inden for 60 s, logges, uden at beskeden stopper det, der sendte den; og fejler
  systemtesten undervejs, stoppes tilsidesættelsen straks (før udløb den af sig selv efter højst 15 min)
- **Reguleringen regnes af integrationen** (før ca. 260 linjer i `script.emhass_reguler`): samme plan, grænser, fasevagt, ladebudget og
  netladning – gennem de samme skrivere. Scriptet findes stadig som en tynd indpakning (`wattlas.reguler`), så hovedafbryderen kan stoppe et
  løb midt i. Kan integrationen ikke indlæses, regulerer intet, og nødstoppet giver inverteren tilbage efter 90 s
- **Reguleringsvagt:** har Wattlas overtaget, men er der ikke gennemført en regulering i 3 minutter (en fejl i koden, eller den nye YAML
  er indlæst før genstarten), sættes inverteren i selvforbrug, og du får besked – én gang pr. stop. Vagten er en automation og virker
  uden integrationen. Fejler en skrivning midt i netladningen, slås netladningen fra, før fejlen meldes
- **Opdatering fra 0.9.x eller ældre kræver to genstarter** (som før 0.7.3): den nye version lægges først på plads efter den første
  genstart, så en genindlæsning af YAML'en i mellemtiden (fx når du gemmer en automation) ikke kan efterlade en regulering uden kode
- **Reguleringen hvert 30. s, genberegningen hvert 5. min, den automatiske genoptagelse, solsalget efter prisen og tilsidesættelsens udløb**
  er integrationens (før fem automationer) – samme tider og betingelser. Udløber en tilsidesættelse, men lykkes skiftet ikke, prøves der igen
  næste minut. Stop, tilbagelevering og nødstop er stadig automationer (de må ikke afhænge af integrationen)
- **Appens daglige historik hentes af integrationen** (tjenesten `wattlas.historik`, recorderens statistik) i stedet for SQL i kortet,
  som krævede Home Assistants SQL-integration og SQLite – samme tal dag for dag (MariaDB/PostgreSQL ikke prøvet). Husprognosens historik runder
  nu præcis som SQLite (fx 6,85 °C, der i computeren er 6,8499…, bliver 6,8)
- **Økonomi: målet følger årstiden.** Før var dagens mål det samme hele året (investeringen ÷ 15 år ÷ 365). Nu fordeles årets mål
  halvt jævnt (batteri og priser sparer hele året) og halvt efter solen (fast fordeling for et sydvendt anlæg i Danmark): fx ca. 21 kr.
  pr. dag i november og 43 kr. i juni ved en investering på 172.000 kr. Årets samlede mål er det samme som før.
- **Elpris: din pris i dag.** Den pris, du faktisk har betalt pr. kWh i dag (hver times køb × timens pris), mod gennemsnittet af dagens
  timer indtil nu – og hvad timingen har sparet. Kun under *Købspris*.

## 0.9.0 (ikke udgivet – indgår i 1.0.0)
- **Ny: op til tre fleksible forbrugere** (ønske fra GitHub). Nummeret er prioriteten: en fælles fasevagt regner en forbruger med, som er
  tændt, men ikke ses i målingerne endnu (lige tændt, eller en termostat, der holder pause), tænder dem på skift og lader de lavere vente,
  mens en højere venter på plads eller lige har fået sin plan. Er der for lidt plads, slukkes det højeste nummer først (en lavere, der bliver
  stående, holder de højere tændt i højst 10 minutter); over hovedsikringen – eller fasegrænsen, hvis den ikke er sat – slukkes alle efter
  1 minut. Forbruger 2 og 3 er slået fra, til du vælger en kontakt. Kan planen ikke regnes med dem, tages de ud én ad gangen (laveste
  prioritet først, elbilen sidst), og du får en besked
- **Rettet: en fleksibel forbruger blev talt med to gange i planen.** Husprognosen trak elbilen fra historikken, men ikke forbrugeren, så
  planen regnede med den både i husets forbrug og som planlagt last. Nu trækkes de kørende forbrugere fra (ny sensor
  `sensor.wattlas_forbrugere_effekt`; en forbruger tælles kun, når husets måling viser mindst dens effekt). Historikken fra før opdateringen
  har ikke tallet, så det retter sig først helt efter ca. 10 dage
- **Wattlas omdøber ikke længere andres entiteter.** Findes Workday eller Energi Data Service under et andet navn, vælger opsætningen
  den og bruger den, i stedet for at omdøbe den (det kunne ødelægge dine egne automationer). Workday kan vælges under *Forbindelser*.
  Vagten mod dobbelte tariffer ser nu på den prissensor, du har valgt
- **App-kortene leveres af integrationen selv** (fra dens egen mappe, indlæst automatisk) i stedet for at blive kopieret til `/config/www/wattlas`.
  En kopi fra en ældre version flyttes til backup-mappen efter genstarten. Er app'en tom efter opdateringen, så genindlæs siden (Ctrl+F5)
- **Sikrere visning:** tilstande fra andre entiteter vises nu altid som tekst i app'en og plan-kortet (ingen HTML)
- **Dokumenteret:** elbilen i *Klar til tid* er allerede med i planen; laderen har sin egen fasevagt og er ikke en fleksibel forbruger
- **Reserven kan sættes ned til 5 %** (før 15 %). Hvor lavt dit batteri må gå, ved din installatør eller batteriets datablad. Et batteri under
  15 % låser ikke længere Wattlas ude: før gik styringen i selvforbrug og kunne ikke lade batteriet op igen, så længe der ikke var sol

### Rettet efter en gennemgang af hele 0.8.0
- **Fleksibel forbruger:** en enfaset forbruger, der er større end fasegrænsen, tændes ikke længere (den blev regnet som trefaset og kunne
  overbelaste sin fase – appen siger nu, hvad man skal rette). En genstart over færdig-tidspunktet gav et døgn uden kørsel; nu startes den nye
  periode alligevel. Fjernes Wattlas, slukkes de forbrugere, Wattlas styrer
- **Elbil-lader:** prøven giver ikke en OCPP- eller Easee-lader sin strøm tilbage efter stoppet (den kunne lade videre uden fasevagt), og en enfaset
  bil på en trefaset lader består nu prøven. Lukker Home Assistant, får en lader, der ikke har bekræftet stoppet, ikke sin strøm tilbage. En gammel
  effektmåling efter en genstart giver ikke plads, der ikke findes. Et kort måleudfald giver ikke længere "uden for målingen" og en halv times pause.
  Fejl af enhver slags fra laderens integration og en utilgængelig kontakt tælles som fejl (med besked), ikke som udført. *Ret, hvad Wattlas fandt*
  beholder OCPP's start-kontakt, og en lader, der kun kan tændes og slukkes, kræver plads til den strøm, den faktisk trækker
- **Den lette hjerne:** importloftet gælder også husets eget forbrug (batteriet dækker en spids over loftet – ellers en tydelig fejl), "hold niveauet"
  helt oppe giver ikke længere *Infeasible*, to laster prøves i den anden rækkefølge, før der gives op, og en last, solen næsten dækker, prissættes
  efter det, den faktisk koster
- **Planen og reguleringen:** planens ladegrænse er højst *maks. ladeeffekt* (før kunne en plan inden for bestillingen blive afvist). Netladningen
  tændes kun, når ladestrømmen faktisk står på det skrevne. Selvforbrug skriver afladegrænsen i hele 500 W (før næsten hver halve minut). En
  netspænding lidt over 250 V er en gyldig måling (netladning kræver stadig 210–250 V). Efter en genstart venter Wattlas på inverterens kontakter og
  stopper netladningen igen, og er skyggen slået til, mens "har overtaget" hænger, gives inverteren tilbage først
- **Varmt vand:** stop og tilbagesætning tælles først som udført, når beholderen viser det (ellers prøves igen). Boosten tændes ikke og stoppes, når en
  fase er over fasegrænsen. Et kort blink i målingerne afbryder ikke længere en boost, og et mål på 0 (fx et tillæg) hæves aldrig
- **Opsætning:** sættes Wattlas op igen (fx ved et inverterskift), vinder de nye tal over hjælpernes gamle. `packages:` længere nede under
  `homeassistant:` giver ikke en dobbelt nøgle. Højvolt: Konfigurer → Elnet/Priser skriver ikke længere A-grænserne fra gamle W-tal. En opdatering,
  der kopieres med bevarede tidsstempler (Samba, unzip), lægges ikke på plads halvt
- **App og regnskab:** reglerne følger sensoren, når intet er ændret lokalt (en anden telefons ændringer blev ellers skrevet over), højst 8 regler.
  Gårsdagens besparelse bogføres også, hvis midnatskørslen blev misset, og en negativ saldo afvises ikke

## 0.8.0
- **Ny: Wattlas' lette hjerne – Wattlas uden EMHASS-app'en.** Ved opsætningen (og senere under *Konfigurer → Hjerne*) vælger du, hvad
  der laver planen: *EMHASS* som før, eller Wattlas' egen lille optimering. Den kræver ingen app og bruger under 0,1 MB hukommelse og ca.
  0,02 sekunder pr. plan, så den kører på små maskiner, hvor EMHASS kan vælte Home Assistant. Den tager præcis samme bestilling og laver
  planen i samme form, så kontrollen af planen, reguleringen, alle grænser, skygge, kortet og hvad-hvis er uændrede. Fleksible forbrugere
  og elbilen lægges i deres billigste tidsrum. Sammenlignet med EMHASS 0.19 på de samme prognoser over 12 novemberdøgn kostede den ca.
  0,4 kr. pr. døgn mere (152,8 mod 152,4 kr.). Ikke afprøvet med sommerens sol og salg endnu
- Indeholder alt fra 0.7.4 (ikke udgivet særskilt):

### 0.7.4
- **Varmt vand: boost.** Har din beholder eller varmepumpe ikke et mål, Wattlas kan hæve, kan Wattlas nu i stedet starte dens boost:
  tænde en kontakt, vælge et valg i en valgliste (fx *engangsopvarmning*) eller trykke på en knap. Kontakten slukkes og valglisten sættes
  tilbage, når timen ikke længere er billig (mindst 30 min), men kun hvis den stadig står, som Wattlas satte den. Er boosten allerede i gang,
  startes den ikke. Højst én opvarmning pr. 3 timer (en kontakt, Wattlas selv har slukket, tidligst igen efter 10 min), så en
  engangsopvarmning ikke startes igen og igen. En kontakt slukkes altid ved stop, også hvis den endnu ikke viser, at den er tændt
- **Varmt vand: forslag i feltet.** Beholder-feltet foreslår nu beholdere, kontakter og boost-valglister (du kan stadig skrive selv),
  og valglistens valg vælges fra listen og gemmes ordret (nogle varmepumper har usynlige tegn i teksten, og valg som "1.50" forbliver tekst). Ingen kendt opsætning ændres: en `water_heater` eller `number` virker som før

- **Små maskiner.** Opsætningen advarer, hvis maskinen har under ca. 3,5 GB RAM eller under 3 GB fri plads (EMHASS bruger ca. 0,5 GB
  og kan gøre Home Assistant ustabil). Mangler EMHASS-app'en, kan du nu fortsætte og skrive adressen på en EMHASS, der kører på en anden
  maskine. INSTALLATION.md beskriver kravene og EMHASS på en anden maskine

**Rettet efter en gennemgang af hele Wattlas:**
- **Elbil-lader, stop.**
  - Et nødstop (laderen adlød ikke grænsen) holder nu en halv times pause i stedet for at starte igen efter få minutter.
  - Et stop sender nu også den laveste strøm til ladere med kontakt/knap og 0 A til Easee, så en lader, der svarer OK uden at stoppe,
    ikke kører videre på fuld strøm.
  - Kommer en sænkning ikke igennem (fx et kort OCPP-udfald), sendes stop igen hvert 10. sekund, til det lykkes.
  - Et OCPP-stop uden kendt transaktion, mens laderen lader (fx efter en genstart af HA), regnes ikke længere som udført.
  - Genindlæses Wattlas, får en lader, der kun stoppes med 0 A, ikke længere fuld strøm. Den gives tilbage, når Wattlas fjernes.
- **Elbil-lader, i øvrigt.**
  - Et kort udfald nulstiller ikke længere bilens udgangspunkt.
  - En målt effekt med omvendt fortegn ligner ikke "står stille".
  - Et kort effekt-udfald giver ikke en halv times pause.
- **Deye, Deye-kloner og SunMate.**
  - Hver hurtig måling (fasernes strøm, net, husforbrug) skal nu være højst 90 s gammel, ikke kun den nyeste. Før kunne én fastfrossen
    strømtang sætte fasegrænsen ud af kraft.
  - Et negativt husforbrug i over 2 minutter (typisk en omvendt strømtang) afviser målingerne, også for Sonnen.
  - Dokumentationen siger nu, at Deye og SunMate ikke selv går tilbage, hvis Home Assistant går ned under netladning.
- **Tilbage til selvforbrug** (når målinger, plan eller kanal svigter).
  - Brugerens reserve holdes nu i stedet for altid 15 %, og stormens 80 %, mens Wattlas styrer (ikke efter tilbagelevering).
  - En utilgængelig programkontakt blokerer ikke længere.
  - Mangler den målte batterispænding, bruges planens grænse.
  - Solsalget slås til igen, når Wattlas giver inverteren tilbage, hvis Wattlas havde slået det fra ved negativ pris.
- **Opdatering og installation.**
  - Går selve konfigurationstjekket i stykker, rulles der nu tilbage alle steder (også ved opstart og i *Konfigurer*).
  - *Konfigurer* afviser at lægge filer, når en nyere version er hentet, men ikke indlæst.
  - En tilbagerulning skriver ikke `configuration.yaml` tilbage, hvis installationen ikke rettede den.
  - En BOM (usynligt tegn i begyndelsen af filen) og en absolut packages-sti håndteres.
  - En forberedt opdatering beder stadig om genstart efter *Genindlæs*.
  - Vagten mod anden styring blokerer ikke længere Home Assistant i op til et par sekunder hver time.
- **App og pakker.**
  - Ny, slettet og tændt/slukket regel bliver nu faktisk gemt, og en fejl ved gem vises.
  - Hvad-hvis' *Brug disse indstillinger* skriver kun de beregnede tal, og kun dem, der er ændret.
  - Den fleksible forbruger tændes ikke i skyggedrift, og feltet er låst, mens den kører.
  - Ugerapporten sendes også uden investering, og kortet viser "ikke sat" i stedet for "1 kr.".
  - *Sparet i år* er nu i år.
  - *Nu*-prisen og tariffen følger husets tidszone og kvarterpriser.
  - "Ingen hjemme" starter ikke forfra ved en genstart.
  - Fejlbanneret forsvinder, når hentningen lykkes.

## 0.7.3
- **Rettet: to genstarter ved opdatering.** Wattlas lægger en ny versions filer på plads, før Home Assistant genstarter, men først når
  filerne har ligget stille i 20 sekunder. Genstartede du hurtigere, skulle der genstartes én gang til. Nu sker det også, mens Home Assistant
  lukker ned, så én genstart er nok. Det virker fra opdateringen *efter* 0.7.3, fordi det er den kørende version, der gør det
- **Rettet: genstartknappen i Reparationer.** Blev genstarten afvist (fx *Another job is running* lige efter en opstart), forsvandt
  reparationen alligevel, og de nye filer blev aldrig indlæst. Nu bliver den stående og siger, at du skal prøve igen om et minut
- **Rettet: elbilens *Højeste strøm* og skønnene på fanen Elbil.** + kunne stadig trykkes over laderens grænse fra opsætningen (fx 32 A
  med en 16 A-lader), og tallet sprang først tilbage efter op til 10 sekunder. Nu stopper + ved grænsen, og den står under feltet. Skønnene
  (*starter ved … · fuld strøm ved …* og ladetiden) regnes nu med det samme ud fra ampere, i stedet for at vente på laderens næste melding
- **Rettet: inverter 2 stod som *Svarer ikke* på Teknik**, selv om den kørte. Valgte man Deyes egen måling af GEN-porten som effekt,
  ledte Teknik efter inverterens målinger under Deyes navn, hvor de ikke findes. Nu bruges hovedinverterens sensorer ikke til det, og under
  *Konfigurer → Inverter 2* kan du vælge en af inverterens **egne** sensorer (så viser Teknik dens strenge og forbindelse) og relæet.
  Finder Teknik slet ingen målinger, står der det i stedet for *Svarer ikke*
- **Tydeligere: solanlæggene ved Sol på Live.** Der står nu kolon efter navnet (*Inverter 2: 174 W*), så navn og tal ikke læses som ét tal

## 0.7.2
- **Elbil: *Kun sol* hedder nu *Solladning*, og du vælger selv blandingen.** Ny indstilling *Tilskud fra net/batteri* (W): så meget
  må bilen tage oven i solens overskud. 0 W er kun sol, som før. Med fx 3 kW starter en trefaset 11 kW-lader på 6 A allerede ved ca. 1,1 kW
  overskud i stedet for 4,1 kW. Appen viser, ved hvilket overskud den starter og når fuld strøm. *Kun fra elnettet* afgør, om tilskuddet
  kommer fra nettet alene eller også fra husbatteriet. **Er tilskuddet større end laderens laveste effekt, lader den også uden sol**, til den pris,
  strømmen har – vil du have de billige timer, så brug *Klar til tid*. Dér er solen stadig kun gratis overskud
- **Rettet: sol til en bil, der kun lader på én fase.** Solens overskud blev delt på laderens tre faser, så en enfaset bil fik en tredjedel af
  den sol, den kunne bruge. Nu regnes der efter den fase, bilen faktisk lader på, når ladningen er i gang (starten regner stadig forsigtigt med tre)

## 0.7.1
- **Rettet: elbilens højeste strøm i appen.** *Højeste strøm* på fanen Elbil kunne trykkes op til 32 A, selv om laderen er sat op til
  fx 16 A. Wattlas har hele tiden brugt den laveste af de to, men nu sættes tallet tilbage, så appen viser den grænse, der gælder
- **Tydeligere: *Fra* hedder nu *Slip laderen*** på fanen Elbil. Den stopper ikke en ladning, der er i gang – Wattlas holder bare op
  med at styre. Vil du stoppe, så vælg *Stop* (prøvet på en rigtig lader: strømmen var væk efter ca. 10 sekunder)
- **Rettet: falsk advarsel fra Spook** om ukendte entiteter i *Wattlas dagsplan* (EMHASS' lastsensorer findes kun, mens lasten er i planen)

## 0.7.0
- **Hvad-hvis: et andet batteri.** Skriv en anden batteristørrelse (0 = intet batteri) og se, hvad planen for de næste timer ville koste.
  Strømmen i batteriet nu og reserven regnes i kWh, så det større batteri ikke får gratis strøm. Batteriets pris er ikke med, og et døgn i
  november siger ikke meget om et helt år
- **Ny: plan mod virkelighed** (Solprognose, avanceret). Kl. 23:50 gemmes planen for næste døgn (`sensor.wattlas_dagsplan`). Dagen efter
  holdes den op mod de målte timer: sol, forbrug og regning, så du kan se, om det er prognosen eller styringen, der rammer ved siden af
- **Ny: varmt vand på billig strøm** (Styring, avanceret, slået fra som standard). Hæver en varmtvandsbeholders mål (`water_heater` eller
  `number`) med op til 10 °C i de billigste timer eller ved soloverskud, højst til beholderens maksimum. Dit eget mål sættes altid tilbage,
  også efter en genstart og når Wattlas fjernes
- **Ny: vagt mod anden styring.** Andre automationer og scripts, der rører de samme indstillinger i inverteren eller laderen som Wattlas,
  vises under Reparationer
- **Ny (eksperimentel): test dit system** (Overvågning, avanceret). Lader og aflader et par minutter gennem den almindelige tilsidesættelse og
  fortæller ud fra den målte batterieffekt, om inverteren gør, hvad Wattlas beder om. Kun når Wattlas styrer
- **Elbil: skøn over ladetiden.** I *Klar til tid* står der ved *Energi* (og ved *lad til*, når bilen er i Home Assistant), hvor længe det
  cirka tager ved laderens fulde strøm, fx *ca. 1 t 50 min ved 11,2 kW*. Skønnet følger med, mens du trykker kWh op og ned. Skrues
  strømmen ned for faserne eller husets forbrug, tager det længere
- **Prøvet og fravalgt: skygger i solprognosen.** Vi byggede og testede en funktion, der hver nat lærte, hvordan solprognosen rammer time
  for time (fx skygge fra træer ved lav sol), og rettede planens prognose derefter. På et anlæg i oktober-november gav det kun ca. 2 % mindre
  fejl time for time og ca. 7 % pr. døgn. Den er taget ud igen: den krævede mere vedligehold og gav ikke den ønskede besparelse. Helios og
  Solcast regner prognosen godt nok, når de har lært anlægget at kende og er sat korrekt op (se [SOLPROGNOSE.md](docs/SOLPROGNOSE.md))
- **Rettet: sommer- og vintertid i husprognosen.** Forbruget tages fra samme klokkeslæt de forrige døgn – før ramte den en time ved siden af
  i op til en uge efter et tidsskift (også i langtidsstatistikken efter en lang ferie). Plan mod virkelighed regner med rigtige tidspunkter,
  så døgn med 23 og 25 timer sammenlignes rigtigt

## 0.6.0
- **Ny: ferie.** Slå *Ferie* til (Styring → *Ferie og storm*) og skriv, hvornår I tager af sted og kommer hjem. I ferien regner planen kun med husets
  standby-forbrug, så den ikke køber strøm til en tom bolig, og fra hjemkomsten med det normale igen, så batteriet er klar. Bagefter tælles
  ferie-dagene ikke med i forbrugshistorikken (efter en lang ferie hentes dagene før ferien i langtidsstatistikken). Husets korttidshistorik rækker nu
  10 døgn tilbage (før 8)
- **Ny: når alle er væk et døgn** (personerne i Home Assistant) regnes der også med standby, til den første kommer hjem
- **Ny: stormvarsel.** Ved et orange eller rødt varsel om storm eller torden fra Meteoalarm (dækker DMI) eller vindstød over 25 m/s i vejrudsigten
  fylder planen batteriet i de billigste timer og tømmer det ikke under 80 %. Kan de billige timer ikke nå det, før stormen begynder, lades der fra
  nettet i god tid, og en tidsstyret *brug batteriet* springes over. En fundet storm holdes til sit slut (højst 3 døgn). Falder nettet ud, holder stormen ikke batteriet tilbage. Kan planen ikke regnes med
  stormen, regnes den med "hold niveauet" og ellers uden (med en besked)
- **Ny: forsigtig solprognose** med Solcast: regn med mindre sol, når Solcast er usikker (mod `pv_estimate10`)
- **Elbil:** *Klar til tid* lader også på gratis sol mellem de planlagte timer – det, huset ikke bruger, og som planen ikke lader husbatteriet med.
  To grænser – *Lad til* fra nettet og *Sol op til* på sol – og *100 % til næste tur*, der slår fra af sig selv, når bilen er fuld eller kobles fra.
  *Kun sol* er uændret
- **Ny: enkel eller avanceret visning.** Appen viser som standard kun det, de fleste bruger. Slå *Avanceret* til (Styring → Indstillinger) for regler,
  hvad-hvis, fleksibel forbruger, ferie og storm, batterislid og elbilens ekstra grænser. Det, der er slået til, vises og virker altid
- **Nye sensorer til egne automationer:** `sensor.wattlas_prisniveau` (billig, normal, dyr) og `binary_sensor.wattlas_problem`
- Alt nyt er slået fra, indtil du slår det til (undtagen solen i *Klar til tid*). Idéerne er inspireret af Energy Pilot (MIT)

## 0.5.1
- **Ny kontakt på fanen Elbil: *Kun fra elnettet*.** Så aflader husbatteriet ikke, mens bilen lader; bilen får strøm fra nettet (og solen), og batteriet må stadig
  lades. Det er den samme indstilling som *Elbil: hold batteriet* under Konfigurer, nu lige ved hånden. Vises ikke for SonnenBatterie, som ikke kan holdes

## 0.5.0
- **Ny, eksperimentel: styring af elbil-laderen.** Vælg din lader under Konfigurer, lad Wattlas prøve den af, og brug den nye fane *Elbil*: lad nu, klar til
  et klokkeslæt, kun sol, stop. Bilen behøver ikke være i Home Assistant. Se [docs/ELBIL.md](docs/ELBIL.md)
- Fuld strøm eller slet ikke; skrues kun ned for faserne og importloftet. Batteriets netladning viger for bilen
- Wattlas ser på, hvad laderen **måler**: stop sendes igen, hvis den ikke stopper, og den stoppes, hvis den trækker mere, end der er bedt om
- EMHASS planlægger bilen sammen med batteriet (som endnu en last). Har du ingen lader valgt, er planen uændret
- Ingen lader valgt = præcis som før
- **Afprøvet** på udviklerens egen 11 kW-lader over OCPP (start, op og ned i strøm, stop, start igen) og i en test-installation gennem Home Assistants
  OCPP-integration mod en falsk lader. Andre mærker kun i de automatiske tests. Se [docs/ELBIL.md](docs/ELBIL.md#hvad-er-afprøvet)
- **Ny: Nordpool og Solcast.** Vælg dem i opsætningen (Forbindelser og prognoser) i stedet for Energi Data Service og Helios. Wattlas omregner selv øre, MWh og moms og deler Solcasts halve timer op i kvarterer

## 0.4.5
- **Ny: to grænser pr. fase.** Sæt *hovedsikringen* (valgfri) under Konfigurer → *Elnet og sikringer*. Så er den eksisterende grænse kun den, der
  *reguleres* efter (fx 23 A), og først sikringen (fx 25 A) stopper noget og giver alarm. En fleksibel forbruger slukkes efter 1 minut over sikringen
  eller 10 minutter over reguleringsgrænsen. Ikke sat = præcis som før
- Alarmen *Høj netbelastning* bruger hovedsikringen, når den er sat. Teksten nævner ikke længere et fast tal

## 0.4.4
- **Ny: automatiske nettariffer.** Vælg dit netselskab (i opsætningen eller under Konfigurer → *Netselskab*), så henter Wattlas nettarif, elafgift og
  Energinets tariffer én gang om dagen, også når de skifter ved sommer, vinter og nytår. Du ser tallene, før de gemmes, og får besked, når de
  ændres. Det gælder husholdninger (*Nettarif C*); elselskabets tillæg og gebyrer taster du stadig selv. Slået fra, indtil du vælger
- Tal, der ikke ser rigtige ud (0, mangler, dobbelt eller andre tidsrum end Wattlas bruger), skrives aldrig: de gamle bliver stående, og du får en reparation
- Påmindelsen 1. januar, 1. april og 1. oktober kommer kun, hvis tarifferne ikke hentes selv
- Data: Energinet (www.energidataservice.dk), CC BY 4.0
- **Ny: hold batteriet, mens elbilen lader.** Vælg laderens effekt under Konfigurer → *Elbil-lader*, så aflader husbatteriet ikke, mens bilen lader (det må
  gerne lades). *Brug batteriet* vinder. Holdet slippes 5 min. efter, at bilen er færdig. Laderen læses kun. Slået fra, indtil du vælger; uden lader er
  reguleringen uændret
- **Husprognosen regner uden elbilen**, når laderen er valgt

## 0.4.3
- **Rettet: ingen plan på solrige dage.** EMHASS' standard tillader højst 9 kW salg og ingen nedregulering. Var der mere sol i overskud, kunne
  opgaven ikke løses, og batteriet fik ingen plan. Wattlas sender nu din grænse for salg og lader EMHASS regne med nedregulering
- **Rettet: planen brugte kun 90 % af batteriet**, medmindre du selv havde ændret EMHASS. Nu 100 %, eller det, du vælger i *Højeste batteriniveau*
  (Wattlas Styring → Styring). Vil du blive på 90 %, så sæt den dér
- **Rettet: en fleksibel forbruger kunne koste hele planen.** Kunne dens timer ikke nås før fristen, fandt EMHASS ingen løsning, og batteriet fik
  ingen plan. Timerne klippes nu til det, der kan nås, og kan opgaven alligevel ikke løses, regnes planen uden forbrugeren. Den tændes
  heller ikke længere på en gammel plan
- **Ny: fasevagt på den fleksible forbruger.** Den tændes kun, når faserne og importloftet har plads; batteriets netladning viger for den, og den
  slukkes, hvis en fase er overskredet i et minut. Så kan den også bruges til en **lader med tænd/sluk** – læs *docs/BRUG.md* først. Ikke
  prøvet på en rigtig lader. **Nyt felt: Faser** (står på 1, som holder mest plads fri – sæt 3 til en trefaset forbruger)
- **Ny: prisvagt.** Er tariffer, øre eller MWh slået til i Energi Data Service, blev tarifferne talt to gange. Opsætningen spærrer nu, og en
  kørende Wattlas viser en reparation
- **Ny: påmindelse om nettariffer** 1. januar, 1. april og 1. oktober
- **Ny: diagnostik-download** til fejlrapporter, uden adresser, nøgler, navne og dine egne entiteter
- **Besked, når startspærren falder**, mens Wattlas styrer. Et udfald af vejr, udetemperatur eller Workday sænker den ikke længere
- **Rettet:** med kvarterpriser fik planen en opdigtet halvtime til sidst. En fasesensor, der slet ikke findes, stopper ikke længere reguleringen med en fejl
- **Rettet:** Spook meldte *Ukendte entiteter* (`sensor.p_deferrable0`), når den fleksible forbruger ikke var i brug
- Reguleringen af batteriet er ellers uændret

## 0.4.2
- **Nye styrekanaler (eksperimentelle, ikke kørt på rigtige anlæg):** SolaX X3-Hybrid G4, Sofar HYD og Solis-hybrider –
  alle trefasede og lokalt via solax_modbus. Vælg dem i opsætningen; krav og begrænsninger står i *docs/STYREKANALER.md*.
  Prøv dem gerne først med *Skygge (vis kun)*
- **Ny styrekanal (eksperimentel):** Growatt SPF off-grid (fx SPF 5000 ES) via Solar Assistants MQTT. Enfaset, ingen nedtælling og intet
  salg – læs begrænsningerne i *docs/STYREKANALER.md*, før styringen slås til
- **Rettet (Growatt):** svarede inverteren langsomt, kunne en ladeordre, der lå i kø, blive sendt, efter at netladningen var stoppet
  (til næste minut). En ny ordre afbryder nu den gamle
- **Én genstart ved opdatering** (før to): når du har hentet en ny version i Markedspladsen, lægger Wattlas dens filer på plads
  med det samme og viser reparationen *Genstart for at fuldføre Wattlas* – typisk inden for et minut. Genstarter du, før den
  er kommet, sker det efter genstarten som før (to genstarter). Gælder fra næste opdatering efter denne
- **Rettet (Deye med ekstra inverter på GEN-porten):** produktionstællerne kunne få falske hop i langtidsstatistikken, når
  GEN-inverterens tæller kom senere end hovedinverterens efter en genstart. Wattlas' egen økonomi var ikke berørt
- Hvad-hvis-beregningens sensorer (`sensor.hh_…`) gemmes ikke længere i databasen. De forsvinder ved hver genstart, og deres
  efterladte langtidsstatistik gav advarslen *Forældreløse langtidsstatistikker* hos dem, der bruger Spook. Har du
  allerede advarslen, så vælg *Ryd disse statistikker* én gang
- **Sikkerhed – EMHASS API-nøglen er ikke længere en tilstand.** Til og med 0.4.1 lå den i `input_text.wattlas_emhass_noegle`. Feltet var
  skjult på skærmen, men alle med adgang til din Home Assistant (også skabeloner og API) kunne læse nøglen. Nu ligger den kun i
  integrationens opsætning sammen med EMHASS-adressen, og integrationen laver selv kaldene. Begge flyttes af sig selv ved opdateringen.
  **Lav gerne en ny nøgle bagefter:** skriv en ny kode i EMHASS-app'ens *emhass_api_token*, genstart app'en, og skriv samme kode under
  Wattlas → *Konfigurer* → Forbindelser og prognoser. Den gamle kan stadig ligge i Home Assistants backupper
- **Ændret:** `rest_command.emhass_…`, `input_text.wattlas_emhass_noegle` og `input_text.wattlas_emhass_adresse` findes ikke mere. Bruger du dem i egne automationer, så kald
  `wattlas.emhass` (*handling* og *data*) i stedet
- **Nyt logo:** en halv sol med et W over et batteri. Skærmbillederne i dokumentationen viser stadig det gamle
- **Rettet (alle invertere): startspærren kunne forhindre stop.** Forsvandt noget påkrævet (fx elprisen eller vejret), mens Wattlas
  netladede, stoppede reguleringen, og netladningen kunne hverken stoppes eller gives tilbage – heller ikke efter en genstart. Har
  Wattlas overtaget, giver den nu inverteren tilbage (selvforbrug) og genoptager selv, når alt er på plads igen
- Ingen andre ændringer i kernens styring

## 0.4.1
- **Konfigurer-knap:** under Indstillinger → Enheder og tjenester → Wattlas → *Konfigurer* kan du rette opsætningens tal
  (batteri, strømme i A, fasegrænse, importloft, priser) og forbindelser (EMHASS, solprognose, vejr). Felterne er udfyldt med de
  nuværende værdier, og ændringerne bruges med det samme
- **Ny styrekanal: to Deye i parallel** (eksperimentel) – master + slave med fælles batteri. Wattlas skriver kun til masteren (Deye kopierer selv til
  slaven) og halverer ladestrøm og effekt, så summen højst er det, planen beder om; nettet og faserne måles på masteren.
  Styringen stopper, hvis slaven ikke følger masteren
- **Skygge-tilstand:** *Skygge (vis kun)* i Wattlas Styring. Wattlas planlægger og regulerer som normalt og viser, hvad den
  ville sende til inverteren, men skriver intet – til nye anlæg, eksperimentelle styrekanaler eller ved siden af den
  styring, du bruger i dag. Slået fra (standard) ændrer den intet
- **Fremad** i appen: hvor længe batteriet rækker efter planen, og den billigste time fra nu af. Begge er også sensorer til
  egne automationer (`sensor.wattlas_batteri_raekker_til`, `sensor.wattlas_billigste_time`)
- **Ny styrekanal: SonnenBatterie** (eksperimentel, bidrag fra hornbech) – lokalt API v2 (fw 1.40+), ingen integration skal
  installeres: adresse og token indtastes i opsætningen. Netladning i de billige timer; solsalg og *gem batteriet* kan ikke
  styres via Sonnens API. Ladestrømmen holdes under det, husets værste fase har plads til (batteriet er enfaset)
- **Rettet (alle invertere):** svarede inverteren ikke, da styringen blev slået fra, glemte Wattlas, at den stadig skyldte at
  sætte den tilbage til selvforbrug. Nu prøver den igen hvert minut, til det lykkes, og fjerner du Wattlas imens, får du
  beskeden om at tjekke inverteren
- Ingen andre ændringer i styringen for de eksisterende kanaler

## 0.4.0
- **Ny styrekanal: Growatt** (eksperimentel) – trefasede hybrid-invertere (MOD/MID TL3-XH) via *solax_modbus* med lokal
  forbindelse. Styrer gennem Growatts VPP-fjernstyring med 10 minutters nedtælling, så inverteren selv går tilbage til normal
  drift, hvis Home Assistant stopper. Growatts elmåler giver ikke fasetal, så fasegrænsen regner med den værste fordeling
  (hele huset på én fase). Ikke kørt på et rigtigt anlæg endnu
- **Ny styrekanal: Deye via ESPHome** (eksperimentel) – til dem, der læser Deye direkte med en ESP32 + RS485
  (klatremis/esphome-for-deye) i stedet for Solarman-loggeren. Samme styring som Deye-kanalen
- **Skift af styrekanal** (fx fra Deye eller Huawei til Growatt) efterlod de gamle registreringer, så nogle sensorer fik "_2" i
  navnet, og køb/salg holdt op med at tælle i appen. Wattlas rydder nu selv op efter genstart (gælder også, hvis man har
  fjernet Wattlas og sat det op igen)
- **Spotpriser pr. kvarter:** planen og besparelsesregnskabet kræver ikke længere præcis én pris pr. time. Med kvarterpriser
  bruges halvtimens gennemsnit (før faldt planen ud). Med timepriser er alt som før
- Batteriets slid i strømpris-tallene følger nu din indstilling (før altid 0,25 kr./kWh)
- Opsætningen advarer, hvis Home Assistant ikke bruger standarddatabasen (SQLite) – husprognosen og appens historik kræver den
- "Selvforsyning i alt" kan ikke længere blive negativ
- Huawei: kun én stop-kommando, når netladning slås fra (før to)
- **Beskeder til telefonen:** sæt modtageren i Wattlas Styring → Overvågning (*Send også til*: `notify.mobile_app_…` eller dit eget
  `script.…`). Før skulle man rette i en fil, som hver opdatering overskrev
- Ingen andre ændringer i styringen for Deye, SunMate og Huawei

## 0.3.1
- **Huawei med EMMA:** fortegnet på EMMA's målinger var vendt forkert (EMMA's *Feed in power* er positiv ved køb – nu bekræftet
  med data fra en rigtig EMMA-A02). I 0.3.0 fik det regnestykke-tjekket til at afvise målingerne, så Wattlas ikke styrede
  et EMMA-anlæg. Stadig eksperimentel: fasetallene og selve batteristyringen under EMMA er ikke bekræftet endnu
- Opsætning med EMMA: du vælger nu EMMA's *Feed in power* (før en fasesensor, der er slået fra som standard og derfor ikke kunne vælges)
- Er Wattlas opdateret uden at Home Assistant er genstartet, siger opsætningen det – i stedet for at vise felter uden tekst
- Ingen ændringer for Deye, SunMate og Huawei uden EMMA

## 0.3.0
- **Ny styrekanal: Huawei** – SUN2000 (hybrid) med LUNA2000-batteri og Huawei-elmåler via [Huawei Solar](https://github.com/wlcrs/huawei_solar).
  Netladning i de billige timer (i 10 minutter ad gangen, så ladningen stopper af sig selv, hvis Home Assistant går ned),
  *gem batteriet* via batteriets afladeeffekt, stop af solsalg og fasegrænse fra elmåleren. Testet mod en simuleret Huawei,
  **ikke kørt i drift endnu** – se [STYREKANALER.md](docs/STYREKANALER.md)
- Opsætningen spørger efter batteri og elmåler for Huawei og regner selv strømgrænserne ud fra effekterne
- **Huawei med EMMA:** elmåler, husforbrug og salgsloft fra EMMA (indbygget eller ekstern måler). Eksperimentel, ikke kørt i drift endnu
- **Regnestykke-tjek for Huawei:** passer sol, batteri, salg og forbrug ikke sammen i 2 minutter (fx et forkert fortegn), styrer Wattlas ikke
- Huawei: når Wattlas holder op med at styre, får batteriet din egen afladeeffekt tilbage, og et stoppet solsalg startes igen. Strømgrænserne følger effekt-indstillingerne
- App: batteriets tekst i live-billedet ligger ikke længere oven i strømkurven; knapperne under *Fleksibel forbruger*
  (og andre +/− og kontakter) viser den nye værdi med det samme; effekt og timer er forklaret; "Push til mobilen"
- **Styring (alle invertere):** netladestrømmen sænkes nu med det samme, når fasegrænsen eller importloftet kræver det.
  Før kunne den blive liggende op til 5 A (ca. 250 W) over for at spare skrivninger til inverteren
- `install.sh` henter seneste udgivelse i stedet for den nyeste kode
- Wattlas' egne tests kører nu automatisk på GitHub, også en ny test af fasegrænse, importloft og ladestrøm

## 0.2.2
- **Rettet:** på telefonen kunne siden hoppe op til toppen, mens man rullede, fordi appen byggede sig selv om hvert 5. sekund. Nu bygges den kun om, når noget faktisk er ændret, og rullepositionen holdes fast
- En ekstra inverter, der slukker om natten, vises som *Sover – for lidt lys* i stedet for en tabel med "unavailable". Svarer den ikke, mens der er sol på hovedanlægget, vises en advarsel
- Billeder fra telefonen på forsiden

## 0.2.1
Klar til Markedspladsens katalog. Ingen ændringer i styringen.
- Automatiske tjek på GitHub (HACS og hassfest)
- Licensfilen er ren MIT, så GitHub genkender den (ansvarsfraskrivelsen står i README og SIKKERHED.md)
- Kodeejer, land og rækkefølge for app-oversigten i manifestet

## 0.2.0
Første udgave med et rigtigt versionsnavn i Markedspladsen.
- Logo i Markedspladsen og under Integrationer
- Markedspladsen viser versionsnavnet og tilbyder kun en opdatering, når der kommer en ny udgave
- Beskrivelse af projektet ([docs/OM_WATTLAS.md](docs/OM_WATTLAS.md)) og kort beskrivelse øverst på forsiden
- Billedguiden forklarer, at Markedspladsen beder om en GitHub-forbindelse første gang
- Genstart-beskeden bliver stående, hvis Wattlas fjernes og tilføjes igen uden genstart
- Fjernes Wattlas, mens inverteren ikke svarer, siger beskeden det og beder dig tjekke tidsprogrammerne
- En ny standardværdi i en senere version når også dem, der allerede har sat Wattlas op

## 0.1.1-alpha
Første offentlige udgave (0.1.0-alpha var en intern testudgave).
- EMHASS-styring med plan-validering, reserveplan, fasegrænse og startspærre
- Tilsidesættelser, tidsstyrede regler, hvad-hvis og fleksibel forbruger
- Styrekanaler: Deye via Solarman, SunMate (ikke testet)
- App: Wattlas (live, økonomi, historik, elpris, solprognose) og Wattlas Styring (styring, regler, planens logik, overvågning, teknik)
- Økonomi, rekorder, ugerapport og besked ved mistet inverterforbindelse
- Integration til Markedspladsen: tjekker forudsætninger med knapper til det, der mangler, opsætning i skærmbilleder,
  installerer og opdaterer selv, genstart-knap under Reparationer, flytter filer til backup ved fjernelse
- `install.sh`: lægger integrationen ind uden Markedspladsen; alt andet (inverter, ekstra inverter, tjek) sker i opsætningen
- Fjernes integrationen, slås styringen fra først, og inverteren sættes til selvforbrug
- Batteriets slidpris spørges der om i opsætningen (forslag 0,25 kr./kWh); *Ugentlig fuldladning* husker dit valg efter genstart
- En opdatering, der fejler, vises under Reparationer; de 3 nyeste backup-mapper gemmes
- Én inverter uden GEN-port-sensor blokerer ikke længere netladning
- Første plan virker på en helt ny installation: husprognosen bruger det aktuelle forbrug, indtil der er 3 dages historik,
  og Wattlas sender selv `set_use_battery` og antal fleksible forbrugere til EMHASS (kun API-nøglen skal sættes i app'en)
- *Maks. køb fra elnettet* og hvad-hvis følger nu dit importloft (0 = ingen ekstra grænse); før kunne nye brugere starte på 1 kW
- Planens-logik-kortet hentes med samme version som app-kortet, så det også opdateres efter en ny version
- Brugsvejledning: [docs/BRUG.md](docs/BRUG.md)
- Alarmen for høj netbelastning følger fasegrænsen (+25 %), og husets kuldejustering er en indstilling
