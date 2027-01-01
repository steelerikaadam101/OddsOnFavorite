from datetime import datetime
from typing import Tuple
from team_mapper import normalize_entity

TEAM_VENUES = {
    "NFL": {
        "Cardinals": "State Farm Stadium (Glendale, AZ)", "Falcons": "Mercedes-Benz Stadium (Atlanta, GA)",
        "Ravens": "M&T Bank Stadium (Baltimore, MD)", "Bills": "Highmark Stadium (Orchard Park, NY)",
        "Panthers": "Bank of America Stadium (Charlotte, NC)", "Bears": "Soldier Field (Chicago, IL)",
        "Bengals": "Paycor Stadium (Cincinnati, OH)", "Browns": "Huntington Bank Field (Cleveland, OH)",
        "Cowboys": "AT&T Stadium (Arlington, TX)", "Broncos": "Empower Field at Mile High (Denver, CO)",
        "Lions": "Ford Field (Detroit, MI)", "Packers": "Lambeau Field (Green Bay, WI)",
        "Texans": "NRG Stadium (Houston, TX)", "Colts": "Lucas Oil Stadium (Indianapolis, IN)",
        "Jaguars": "EverBank Stadium (Jacksonville, FL)", "Chiefs": "Arrowhead Stadium (Kansas City, MO)",
        "Raiders": "Allegiant Stadium (Las Vegas, NV)", "Chargers": "SoFi Stadium (Inglewood, CA)",
        "Rams": "SoFi Stadium (Inglewood, CA)", "Dolphins": "Hard Rock Stadium (Miami Gardens, FL)",
        "Vikings": "U.S. Bank Stadium (Minneapolis, MN)", "Patriots": "Gillette Stadium (Foxborough, MA)",
        "Saints": "Caesars Superdome (New Orleans, LA)", "Giants": "MetLife Stadium (East Rutherford, NJ)",
        "Jets": "MetLife Stadium (East Rutherford, NJ)", "Eagles": "Lincoln Financial Field (Philadelphia, PA)",
        "Steelers": "Acrisure Stadium (Pittsburgh, PA)", "49ers": "Levi's Stadium (Santa Clara, CA)",
        "Seahawks": "Lumen Field (Seattle, WA)", "Buccaneers": "Raymond James Stadium (Tampa, FL)",
        "Titans": "Nissan Stadium (Nashville, TN)", "Commanders": "Northwest Stadium (Landover, MD)",
    },
    "CFB": {
        "Georgia": "Sanford Stadium (Athens, GA)", "Byu": "LaVell Edwards Stadium (Provo, UT)",
        "Alabama": "Bryant-Denny Stadium (Tuscaloosa, AL)", "Ohio State": "Ohio Stadium (Columbus, OH)",
        "Texas": "DKR-Texas Memorial Stadium (Austin, TX)", "Oregon": "Autzen Stadium (Eugene, OR)",
        "Notre Dame": "Notre Dame Stadium (South Bend, IN)", "Penn State": "Beaver Stadium (University Park, PA)",
        "Michigan": "Michigan Stadium (Ann Arbor, MI)", "Tennessee": "Neyland Stadium (Knoxville, TN)",
        "Lsu": "Tiger Stadium (Baton Rouge, LA)", "Clemson": "Memorial Stadium (Clemson, SC)",
        "Florida State": "Doak Campbell Stadium (Tallahassee, FL)", "Miami": "Hard Rock Stadium (Miami Gardens, FL)",
        "Oklahoma": "Memorial Stadium (Norman, OK)", "Ole Miss": "Vaught-Hemingway Stadium (Oxford, MS)",
        "Texas A&M": "Kyle Field (College Station, TX)", "Iowa": "Kinnick Stadium (Iowa City, IA)",
        "Iowa State": "Jack Trice Stadium (Ames, IA)", "Wisconsin": "Camp Randall Stadium (Madison, WI)",
        "Missouri": "Faurot Field (Columbia, MO)", "Kansas State": "Bill Snyder Family Stadium (Manhattan, KS)",
        "Utah": "Rice-Eccles Stadium (Salt Lake City, UT)", "Colorado": "Folsom Field (Boulder, CO)",
        "Arizona State": "Mountain America Stadium (Tempe, AZ)", "Boise State": "Albertsons Stadium (Boise, ID)",
        "Smu": "Gerald J. Ford Stadium (Dallas, TX)", "Indiana": "Memorial Stadium (Bloomington, IN)",
        "Florida": "Ben Hill Griffin Stadium (Gainesville, FL)", "Auburn": "Jordan-Hare Stadium (Auburn, AL)",
        "South Carolina": "Williams-Brice Stadium (Columbia, SC)", "Louisville": "L&N Stadium (Louisville, KY)",
        "Memphis": "Simmons Bank Liberty Stadium (Memphis, TN)", "Louisiana Tech": "Joe Aillet Stadium (Ruston, LA)",
    },
    "NBA": {
        "Hawks": "State Farm Arena (Atlanta, GA)", "Celtics": "TD Garden (Boston, MA)",
        "Nets": "Barclays Center (Brooklyn, NY)", "Hornets": "Spectrum Center (Charlotte, NC)",
        "Bulls": "United Center (Chicago, IL)", "Cavaliers": "Rocket Mortgage FieldHouse (Cleveland, OH)",
        "Mavericks": "American Airlines Center (Dallas, TX)", "Nuggets": "Ball Arena (Denver, CO)",
        "Pistons": "Little Caesars Arena (Detroit, MI)", "Warriors": "Chase Center (San Francisco, CA)",
        "Rockets": "Toyota Center (Houston, TX)", "Pacers": "Gainbridge Fieldhouse (Indianapolis, IN)",
        "Clippers": "Intuit Dome (Inglewood, CA)", "Lakers": "Crypto.com Arena (Los Angeles, CA)",
        "Grizzlies": "FedExForum (Memphis, TN)", "Heat": "Kaseya Center (Miami, FL)",
        "Bucks": "Fiserv Forum (Milwaukee, WI)", "Timberwolves": "Target Center (Minneapolis, MN)",
        "Pelicans": "Smoothie King Center (New Orleans, LA)", "Knicks": "Madison Square Garden (New York, NY)",
        "Thunder": "Paycom Center (Oklahoma City, OK)", "Magic": "Kia Center (Orlando, FL)",
        "76ers": "Wells Fargo Center (Philadelphia, PA)", "Suns": "Footprint Center (Phoenix, AZ)",
        "Trail Blazers": "Moda Center (Portland, OR)", "Kings": "Golden 1 Center (Sacramento, CA)",
        "Spurs": "Frost Bank Center (San Antonio, TX)", "Raptors": "Scotiabank Arena (Toronto, ON)",
        "Jazz": "Delta Center (Salt Lake City, UT)", "Wizards": "Capital One Arena (Washington, DC)",
    },
}

def resolve_venue_and_neutral(sport: str, home_team: str, away_team: str, game_date: str) -> Tuple[str, bool]:
    sp = (sport or "").strip().upper()
    hm_norm = normalize_entity(sp, home_team or "")
    is_neutral = False
    venue_label = ""
    try:
        dt = datetime.strptime((game_date or "")[:10], "%Y-%m-%d")
        m, d = dt.month, dt.day
        if sp == "CFB" and ((m == 12 and d >= 13) or (m == 1 and d <= 25)):
            is_neutral = True
            venue_label = "Neutral Site — Bowl / CFP Venue"
        elif sp == "NFL" and m == 2 and d <= 15:
            is_neutral = True
            venue_label = "Neutral Site — Super Bowl Venue"
        elif sp == "CBB" and ((m == 3 and d >= 10) or (m == 4 and d <= 10)):
            is_neutral = True
            venue_label = "Neutral Site — Tournament Venue"
    except Exception:
        pass
    if not is_neutral:
        venue_label = TEAM_VENUES.get(sp, {}).get(hm_norm) or f"{home_team} Home Venue"
    return venue_label, is_neutral
