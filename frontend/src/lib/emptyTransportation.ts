import type { Transportation as TransportationType } from '#lib/types.js';

export function createEmptyTransportation(): TransportationType {
	return {
		id: '',
		user: '',
		name: '',
		type: '',
		description: null,
		rating: null,
		link: null,
		date: null,
		end_date: null,
		start_timezone: null,
		end_timezone: null,
		flight_number: null,
		from_location: null,
		to_location: null,
		origin_latitude: null,
		origin_longitude: null,
		destination_latitude: null,
		destination_longitude: null,
		start_code: null,
		end_code: null,
		is_public: false,
		distance: null,
		price: null,
		price_currency: 'USD',
		collection: null,
		created_at: '',
		updated_at: '',
		images: [],
		attachments: []
	};
}
