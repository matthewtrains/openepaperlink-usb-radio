partdown 2
assembly "ESP32-C6 radio case with screen" {
  use base = part("base.part")
  use c6 = part("c6.part")
  use radio = part("radio.part")
  use plugs = part("plugs.part")
  use mast = part("mast.part")
  use screen = part("screen.part")
  use screen_plugs = part("screen_plugs.part")
  use lid = part("lid.part")
  use screen_back = part("screen_back.part")
  use lid_accent = part("lid_accent.part")
  use fit_test = part("fit_test.part")
  use c6_test = part("c6_test.part")
  joint c6_in = fixed(base.o, c6.o, same_way: true)
  joint radio_in = fixed(base.o, radio.o, same_way: true)
  joint plugs_on = fixed(base.o, plugs.o, same_way: true)
  // The mast stands in the base, and the lid comes down over it
  joint mast_in = fixed(base.o, mast.o, same_way: true)
  joint lid_up = prismatic(base.o, lid.o, same_way: true, limit: 0..110, at: 0)
  joint accents_in = fixed(lid.o, lid_accent.o, same_way: true)
  joint screen_in = fixed(lid.o, screen.o, same_way: true)
  joint back_on = fixed(lid.o, screen_back.o, same_way: true)
  joint screen_plugs_on = fixed(base.o, screen_plugs.o, same_way: true)
  // Printed first, beside the case
  joint test_beside = fixed(base.o, fit_test.o, same_way: true, offset_a: place(origin: [6, -60, 0], z: [0, 0, 1], x: [1, 0, 0]))
  joint c6_test_beside = fixed(base.o, c6_test.o, same_way: true, offset_a: place(origin: [0, 60, 0], z: [0, 0, 1], x: [1, 0, 0]))
}
