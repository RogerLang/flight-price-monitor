import unittest
import logging
from core.flight_filter import metadata, as_prices, qunar_offers, tongcheng_offers
import json

class FlightFilterTest(unittest.TestCase):
    def setUp(self):
        self.rules={"airlines":["MU","CZ"],"depart_after":"12:30","depart_before":"18:00"}
        self.log=logging.getLogger("test")
        self.flight={"flightNo":"MU5702","departureAirportCode":"PKX","arrivalAirportCode":"KMG","departureTime":"12:30","arrivalTime":"15:50","isDirect":True}
    def filtered(self,offers):
        return as_prices(offers,"qunar","PKX","KMG","2027-01-31",self.rules,self.log)
    def test_boundaries_and_airports(self):
        good=metadata(self.flight)|{"price":1200}
        bad=[good|{"departure_airport":"PEK"},good|{"flight_no":"CA1234"},good|{"depart_time":"12:29"},good|{"depart_time":"18:01"},good|{"departure_airport":""}]
        self.assertEqual(len(self.filtered(bad+[good,good|{"price":1100}])),1)
        self.assertEqual(self.filtered([good,good|{"price":1100}])[0].price,1100)
    def test_excluded_flight_number(self):
        self.rules["exclude_flight_nos"]=["MU8089","MU8257","MU8191","MU8124"]
        good=metadata(self.flight)|{"price":1200}
        excluded=good|{"flight_no":"MU8089"}
        self.assertEqual([p.flight_no for p in self.filtered([good,excluded,good|{"flight_no":"MU8257"},good|{"flight_no":"MU8191"},good|{"flight_no":"MU8124"}])],["MU5702"])
    def test_transfer_and_codeshare(self):
        self.assertIsNone(metadata(self.flight|{"isTransfer":True}))
        self.assertIsNone(metadata(self.flight|{"segments":[{},{}]}))
        self.assertIsNone(metadata(self.flight|{"operatingFlightNo":"CA1234"}))
    def test_no_route_minimum(self):
        raw={"data":{"minPrice":100,"flights":[self.flight|{"minPrice":1200}]}}
        self.assertEqual(self.filtered(qunar_offers(json.dumps(raw),self.log))[0].price,1200)
        self.assertEqual(qunar_offers(json.dumps({"data":{"minPrice":100}}),self.log),[])
    def test_tongcheng_policy(self):
        flt=self.flight|{"lps":[{"atp":100,"brs":[{"al":0}]},{"atp":1200,"brs":[{"al":3}]}]}
        raw=[{"text":json.dumps({"data":{"lp":100,"fl":[flt]}})}]
        self.assertEqual(self.filtered(tongcheng_offers(raw,lambda b:b[0]["al"]>0,self.log))[0].price,1200)

if __name__=="__main__": unittest.main()
