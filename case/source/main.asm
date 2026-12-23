partdown 2
assembly "USB radio case" {
  use base = part("base.part")
  use s3 = part("s3.part")
  use radio = part("radio.part")
  use plugs = part("plugs.part")
  use mast = part("mast.part")
  use lid = part("lid.part")
  use lid_accent = part("lid_accent.part")
  use fit_test = part("fit_test.part")
  use diffuser = part("diffuser.part")
  joint s3_in = fixed(base.o, s3.o, same_way: true)
  joint radio_in = fixed(base.o, radio.o, same_way: true)
  joint plugs_on = fixed(base.o, plugs.o, same_way: true)
  // The mast stands in the base, and the lid comes down over it
  joint mast_in = fixed(base.o, mast.o, same_way: true)
  joint lid_up = prismatic(base.o, lid.o, same_way: true, limit: 0..110, at: 0)
  joint accents_in = fixed(lid.o, lid_accent.o, same_way: true)
  joint diffuser_in = fixed(base.o, diffuser.o, same_way: true)
  // Printed first, beside the case
  joint test_beside = fixed(base.o, fit_test.o, same_way: true, offset_a: place(origin: [-35, -115, 0], z: [0, 0, 1], x: [1, 0, 0]))
}
