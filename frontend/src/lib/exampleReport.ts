import type { Report } from './reports'

/**
 * A fixed sample report for /example and the Home example section, so people can
 * see a full report before they check their own land. No API call: the strings
 * follow the AI service's wording (ai-microservice/main.py, pricing.py) and the
 * office list follows backend/main.py.
 */
export const EXAMPLE_REPORT: Report = {
  id: 'example',
  createdAt: '2026-12-01T09:00:00+08:00',
  input: {
    location: 'Sabang, Lipa, Batangas',
    data: {
      distance_to_amenities: 2.4,
      population_growth: 2.3,
      gdp_growth: 5.8,
      infrastructure_score: 7.5,
      typhoon_risk: 4,
      proximity_to_mall: 3.1,
      proximity_to_school: 0.9,
      proximity_to_hospital: 2.6,
      news_text: '',
    },
  },
  result: {
    location: 'Sabang, Lipa, Batangas',
    category: 'A to B+ (High Growth)',
    predicted_price_sqm: 11090,
    price_low: 9400,
    price_high: 12800,
    confidence: 'medium',
    growth_score: 78,
    insights: [
      'Suburban prices with room to rise',
      'Closest reference area is Lipa City proper, 2.1 km away',
      'Strong growth signals',
      'The regional economy is growing fast',
      'More people are moving in, which raises demand',
      'Good roads and utilities support prices',
    ].join(' | '),
    feature_analysis: { amenity_score: 7.2, economic_score: 7.8, risk_score: 3.4 },
    comps: [
      { name: 'Lipa City proper', province: 'Batangas', lat: 13.9411, lon: 121.1631, distance_km: 2.1, price_low: 10500, price_high: 14000 },
      { name: 'Malvar', province: 'Batangas', lat: 14.0446, lon: 121.1583, distance_km: 11.5, price_low: 7000, price_high: 10000 },
      { name: 'Tanauan', province: 'Batangas', lat: 14.0863, lon: 121.1497, distance_km: 16.3, price_low: 8000, price_high: 12500 },
    ],
    offices: [
      { kind: 'assessor', name: "Lipa Assessor's Office", purpose: 'Tax declaration and the assessed value of the lot' },
      { kind: 'bir', name: 'BIR Revenue District Office for Lipa', purpose: "Zonal value, the government's minimum value for taxes" },
      { kind: 'registry', name: 'Registry of Deeds, Batangas', purpose: 'Certified true copy of the title, to check the owner and any liens' },
      { kind: 'planning', name: 'Lipa Planning and Development Office', purpose: 'Zoning, and whether the lot can be built on' },
    ],
    geo_data: {
      name: 'Sabang',
      display_name: 'Sabang, Lipa, Batangas',
      barangay: 'Sabang',
      locality: 'Lipa',
      province: 'Batangas',
      region: 'CALABARZON',
      lat: 13.9318,
      lon: 121.1752,
      kind: 'center',
      source: 'openstreetmap',
      amenities: [
        { type: 'mall', name: null, lat: 13.9502, lon: 121.1621, distance_km: 3.1 },
        { type: 'school', name: null, lat: 13.9372, lon: 121.1801, distance_km: 0.9 },
        { type: 'hospital', name: null, lat: 13.9455, lon: 121.1588, distance_km: 2.6 },
        { type: 'center', name: null, lat: 13.9411, lon: 121.1631, distance_km: 2.4 },
      ],
    },
  },
}
