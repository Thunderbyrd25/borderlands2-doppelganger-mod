import unrealsdk

pawns = unrealsdk.find_all("WillowAIPawn")
live = [p for p in pawns if p.Controller is not None]
target = live[0]
mind = target.Controller

controllers = unrealsdk.find_all("WillowPlayerController")
real_controllers = [c for c in controllers if c.Pawn is not None]
pc = real_controllers[0]
player = pc.Pawn

unrealsdk.logging.info(f"[test_follow] target={target} mind={mind}")
unrealsdk.logging.info(f"[test_follow] pc={pc} player={player}")

mind.FollowActor = player
mind.FollowMinDist = 150.0
mind.FollowMaxDist = 400.0
mind.bScriptedCanAttack = True
unrealsdk.logging.info("[test_follow] follow properties set successfully")
