partdown 2
assembly "Small hub on a WT32-SC01 Plus" {
  use shell = part("shell.part")
  use radio = part("radio.part")
  use radio_tab = part("radio_tab.part")
  use stand = part("stand.part")
  use mast = part("mast.part")
  use display = part("display.part")
  use plugs = part("plugs.part")
  use display_test = part("display_test.part")
  joint stands = fixed(world, shell.stand, same_way: true)
  joint stand_on = fixed(shell.o, stand.o, same_way: true)
  joint radio_in = fixed(shell.o, radio.o, same_way: true)
  joint radio_tab_on = fixed(shell.o, radio_tab.o, same_way: true)
  // Pushed in with its ears upright, then turned a quarter
  joint mast_in = fixed(shell.o, mast.o, same_way: true)
  joint display_out = prismatic(shell.o, display.o, same_way: true, limit: 0..80, at: 0)
  joint plugs_on = fixed(shell.o, plugs.o, same_way: true)
  joint test_beside = fixed(shell.o, display_test.o, same_way: true, offset_a: place(origin: [0, -110, 0], z: [0, 0, 1], x: [1, 0, 0]))
  check no_collisions(sweep: [])
}
