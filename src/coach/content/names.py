"""The names the exercises on games use: the games and their makers, places and heroes, the players and the teams. They
belong to others, so a setting can hide them (``COACH_HIDE_GAME_NAMES``): an exercise on a game with one of them anywhere
in it, its explanations included, is then not shown, and the games are offered as one topic (founder, 2026-12-31).

They are found in the text when an exercise is picked, by one pattern that Python and Postgres read alike, so nothing is
stored with the exercises, and a name added here hides from the next start on. Many are ordinary words or first names
too, so the exercises on the other built-in interests are not looked at (``NAMELESS``); those on a topic of a learner's
own are, for it may be a game. Tests hold that no exercise on those interests is about a game, and that a word in
capitals which is neither here nor known as an ordinary one stands in no exercise on a game (a Chinese name has its
pinyin in capitals). All the exercises the list let through were read as well (2026-12-31), and a few descriptions that
fit one hero alone are in it since. The words of the genre (jungle, payload, blue buff) are nobody's."""

import json
import re
from dataclasses import asdict

from coach.content.model import GAMES, INTERESTS, Exercise

NAMELESS: tuple[str, ...] = tuple(interest for interest in INTERESTS if interest not in GAMES)

_GAMES = """
League of Legends|LoL|League|Wild Rift|Teamfight Tactics|Valorant|Arcane|Riot|Overwatch|Overwash|Blizzard|Marvel|Rivals
|NetEase|LCK|LEC|LPL|LCS|Worlds|Challenger|Strategist|Duelist|Quick Play|Quick Match|Play of the Game
|Лига|Лиги|Лиге|Лигу|Лигой|Овервотч[а-яё]*|Марвел[а-яё]*|Райвалс|英雄联盟|守望先锋|漫威|争锋
"""
_PLACES = """
Rift|Howling Abyss|ARAM|Runeterra|Demacia|Noxus|Piltover|Zaun|Ionia|Freljord|Bilgewater|Targon|Shurima|[Nn]exus|[Nn]exo|Baron
|Nashor|Herald|[Pp]oro|[Pp]entakill|King['’]?s Row|Hanamura|Numbani|Ilios|Watchpoint|Dorado|Eichenwalde|Junkertown|Lijiang|Rialto
|Anubis|Volskaya|Suravasa|Runasapi|Hanaoka|Arclight|Klyntar|Wakandan?|Asgard|Asgardian|Yggsgard|Krakoa|Tokyo 2099|Nepal map
|[Нн]ексус[а-яё]*|[Пп]ентакилл[а-яё]*|[Пп]оро|Нашор[а-яё]*|Барон[а-яё]*|Асгард[а-яё]*|Ваканд[а-яё]*|Пилтовер[а-яё]*|Кингс[ -]Роу|Илиос[а-яё]*
|Айхенвальд[а-яё]*
"""
_LEAGUE = """
Aatrox|Ahri|Akali|Akshan|Alistar|Ambessa|Amumu|Anivia|Annie|Aphelios|Ashe|Aurelion Sol|Aurora|Azir|Bard|Bel['’]Veth
|Blitzcrank|Brand|Braum|Briar|Caitlyn|Camille|Cassiopeia|Cho['’]Gath|Corki|Darius|Diana|Mundo|Draven|Ekko|Elise
|Evelynn|Ezreal|Fiddlesticks|Fiora|Fizz|Galio|Gangplank|Garen|Gnar|Gragas|Graves|Gwen|Hecarim|Heimerdinger|Hwei
|Illaoi|Irelia|Ivern|Janna|Jarvan|Jax|Jayce|Jhin|Jinx|K['’]Sante|Kai['’]Sa|Kalista|Karma|Karthus|Kassadin|Katarina
|Kayle|Kayn|Kennen|Kha['’]Zix|Kindred|Kled|Kog['’]Maw|LeBlanc|Lee Sin|Leona|Lillia|Lissandra|Lucian|Lulu|Lux|Malphite
|Malzahar|Maokai|Master Yi|Mel|Milio|Miss Fortune|Mordekaiser|Morgana|Naafiri|Nami|Nasus|Nautilus|Neeko|Nidalee|Nilah
|Nocturne|Nunu|Olaf|Orianna|Ornn|Pantheon|Poppy|Pyke|Qiyana|Quinn|Rakan|Rammus|Rek['’]Sai|Rell|Renata|Renekton|Rengar
|Riven|Rumble|Ryze|Samira|Sejuani|Senna|Seraphine|Sett|Shaco|Shen|Shyvana|Singed|Sion|Sivir|Skarner|Smolder|Sona
|Soraka|Swain|Sylas|Syndra|Tahm Kench|Taliyah|Talon|Taric|Teemo|Thresh|Tristana|Trundle|Tryndamere|Twisted Fate|Udyr
|Urgot|Varus|Vayne|Veigar|Vel['’]Koz|Vex|Vi|Viego|Viktor|Vladimir|Volibear|Warwick|Willump|Wukong|Xayah|Xerath|Xin Zhao
|Yasuo|Yone|Yorick|Yunara|Yuumi|Zaahen|Zac|Zed|Zeri|Ziggs|Zilean|Zoe|Zyra|Flash
|Джинкс[а-яё]*|Ясуо|Гарен[а-яё]*|Дариус[а-яё]*|Тимо|Треш[а-яё]*|Блицкранк[а-яё]*|Мальфит[а-яё]*|Насус[а-яё]*|Амуму
|Эзреал[а-яё]*|Волибир[а-яё]*|Чо['’]?Гат[а-яё]*|Юми|Шако|Ари
"""
_OVERWATCH = """
Ana|Anran|Baptiste|Bastion|Brigitte|Cassidy|D\\.Va|Domina|Doomfist|Echo|Emre|Freja|Genji|Hammond|Hanzo|Hazard|Hog
|Illari|Jetpack Cat|Junker Queen|Junkrat|Juno|Kiriko|Lifeweaver|L[uú]cio|Mauga|Mei|Mercy|Mizuki|Moira|Orisa|Pharah
|Ramattra|Reaper|Rein|Reinhardt|Roadhog|Sigma|Sojourn|Soldier:? 76|Sombra|Symmetra|Torbj[oö]rn|Tracer|Vendetta
|Venture|Widow|Widowmaker|Winston|Wrecking Ball|Wuyang|Zarya|Zenyatta|hamster in a giant metal ball
|Гэндзи|Хан?дзо|Ханзо|Р[ае][ий]нхардт[а-яё]*|Уинстон[а-яё]*|Мерси|Мёрси|Лусио|Трейсер|Сомбр[а-яё]+|Симметр[а-яё]+
|Роудхог[а-яё]*|Турбосвин[а-яё]*|Крысавчик[а-яё]*|Торбьорн[а-яё]*|Роков[а-яё]+ [Вв]дов[а-яё]+|Дзенъятт[а-яё]*
|Бастион[а-яё]*|Фарр?[ауые]
"""
_MARVEL = """
Adam Warlock|Warlock|Angela|Ant-Man|Avenger|Black Panther|Black Widow|Blade|Bruce Banner|Bucky|Cap|Captain America
|Cloak|Dagger|Daredevil|Deadpool|Doom|Emma|Fantastic Four|Gambit|Groot[A-Za-z]*
|Guardians of the Galaxy|Hawkeye|Hela|Hulk|Human Torch|Hydra|Invisible Woman|Iron Fist|Iron Man|Jeff|Loki|Logan
|Luna|Magik|Magneto|Mantis|Mister Fantastic|Mr\\.? Fantastic|Mjolnir|Moon Knight|Namor|Panther|Peni|Peter Parker
|Phoenix|Psylocke|Punisher|[Rr]accoon|Rocket|Rogue|Scarlet Witch|Spider-?Man|Spidey|Squirrel Girl|Star-Lord|Stark|Storm
|Strange|Symbiote|Thanos|[Tt]he Thing|Thor|Ultron|Vanguard|Venom|Wanda|Winter Soldier|Wolverine|X-Men|huge green man
|蜘蛛侠|钢铁侠|Грут[а-яё]*|Веном[а-яё]*|Локи|Халк[а-яё]*|Магнето|Мантис|Росомах[а-яё]+|Дэдпул[а-яё]*
|Человек[а-яё]*-паук[а-яё]*|Железн[а-яё]+ [Чч]еловек[а-яё]*|Человек[а-яё]*-[Фф]акел[а-яё]*|Люд[а-яё]+ Икс
|Мстител[а-яё]+|Страж[а-яё]* Галактики|Капитан[а-яё]* Америк[а-яё]+|Ч[её]рн[а-яё]+ [Пп]антер[а-яё]+
|Соколин[а-яё]+ [Гг]лаз[а-яё]*|Стрэндж[а-яё]*|Старк[а-яё]*|Танос[а-яё]*|Нэмор[а-яё]*|Лун[а-яё]+ Сноу
|Девушк[а-яё]+-белк[а-яё]+|Доктор[а-яё]* Дум[а-яё]*
"""
_PLAYERS = """
Faker|Keria|Gumayusi|Oner|Zeus|Chovy|Show[Mm]aker|Caps|Rekkles|Uzi|Deft|Canyon|Ruler|Doublelift|T1|G2|SKT|Fnatic|Gen\\.G
|Cloud9|Фейкер[а-яё]*
"""
_LETTER = "0-9A-Za-zÀ-ɏА-яЁё"  # by code point, for ``\\w`` depends on the database's locale
_LISTS = (_GAMES, _PLACES, _LEAGUE, _OVERWATCH, _MARVEL, _PLAYERS)
_NAMES = "|".join(names.replace("\n", "") for names in _LISTS)
# A name with no letter before it and none after it but the ending of its plural. It takes the characters around it in
# place of looking at them (``(?<!...)``), which Postgres does slowly. Chinese names may stand in the middle of a line.
PATTERN = f"(?:^|[^{_LETTER}])(?:{_NAMES})(?:e?s)?(?:$|[^{_LETTER}])"
_FOUND = re.compile(PATTERN)


def names_in(text: str) -> bool:
    """Whether ``text`` names a game or anything of one."""
    return _FOUND.search(text) is not None


def named(exercise: Exercise) -> bool:
    """Whether ``exercise``, on a game or on a topic of a learner's own, names a game or anything of it in any of its
    texts."""
    return exercise.interest not in NAMELESS and names_in(json.dumps(asdict(exercise), ensure_ascii=False))
