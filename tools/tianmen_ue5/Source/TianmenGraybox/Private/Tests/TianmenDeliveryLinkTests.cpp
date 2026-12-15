#include "../TianmenDeliveryLink.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Dom/JsonObject.h"
#include "IPAddress.h"
#include "Misc/AutomationTest.h"
#include "Serialization/JsonSerializer.h"
#include "SocketSubsystem.h"
#include "Sockets.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenDeliveryLinkTest, "Tianmen.Delivery.Loopback",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenDeliveryLinkTest::RunTest(const FString& Parameters)
{
    ISocketSubsystem* Net = ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM);
    if (!TestNotNull(TEXT("Socket subsystem"), Net)) { return false; }
    auto Server = Net->CreateUniqueSocket(NAME_DGram, TEXT("DeliveryTest"), FNetworkProtocolTypes::IPv4);
    auto Endpoint = Net->CreateInternetAddr(FNetworkProtocolTypes::IPv4);
    Endpoint->SetLoopbackAddress();
    Endpoint->SetPort(0);
    if (!TestTrue(TEXT("Test server can listen"), Server && Server->Bind(*Endpoint) && Server->SetNonBlocking(true)))
    {
        return false;
    }
    Server->GetAddress(*Endpoint);
    const FString Token = FGuid::NewGuid().ToString(EGuidFormats::Digits);
    FTianmenDeliveryLink Client;
    TestFalse(TEXT("Reject unconfigured port"), Client.Open(0, Token));
    TestFalse(TEXT("Reject bad token"), Client.Open(Endpoint->GetPort(), TEXT("bad")));
    if (!TestTrue(TEXT("Open loopback link"), Client.Open(Endpoint->GetPort(), Token))) { return false; }

    auto ClientAddr = Net->CreateInternetAddr(FNetworkProtocolTypes::IPv4);
    FString Packet;
    auto ReadInput = [&]() -> TSharedPtr<FJsonObject>
    {
        int32 Count = 0;
        uint8 Buffer[1024];
        TSharedPtr<FJsonObject> Input;
        if (Server->Wait(ESocketWaitConditions::WaitForRead, FTimespan::FromSeconds(1))
            && Server->RecvFrom(Buffer, sizeof(Buffer), Count, *ClientAddr) && Count > 0)
        {
            const FUTF8ToTCHAR Text(reinterpret_cast<const ANSICHAR*>(Buffer), Count);
            Packet = FString(Text.Length(), Text.Get());
            FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Packet), Input);
        }
        return Input;
    };
    Client.Send(1.0, -0.5, false, 14, true, 1, TEXT("park"), false);
    auto Input = ReadInput();
    if (!TestTrue(TEXT("Received input"), Input.IsValid())) { return false; }
    // The Python bridge rejects floating-point values even if they round to an integer.
    TestTrue(TEXT("Integer fields are written as JSON integers"), Packet.Contains(TEXT("\"v\":2,"))
        && Packet.Contains(TEXT("\"seq\":1,")) && Packet.Contains(TEXT("\"limit\":14,"))
        && Packet.Contains(TEXT("\"action_id\":1,")));
    TestEqual(TEXT("First sequence"), Input->GetIntegerField(TEXT("seq")), 1);
    TestEqual(TEXT("Input kind"), Input->GetStringField(TEXT("kind")), FString(TEXT("input")));
    TestEqual(TEXT("Steering"), Input->GetNumberField(TEXT("steer")), -0.5);
    TestEqual(TEXT("Action"), Input->GetStringField(TEXT("action")), FString(TEXT("park")));
    Client.Send(1.0, 1.0, false, 14, false, 1, TEXT(""), false);
    Input = ReadInput();
    if (!TestTrue(TEXT("Received focus loss"), Input.IsValid())) { return false; }
    TestEqual(TEXT("No throttle when unfocused"), Input->GetNumberField(TEXT("throttle")), 0.0);
    TestEqual(TEXT("No steering when unfocused"), Input->GetNumberField(TEXT("steer")), 0.0);
    TestTrue(TEXT("Stop when unfocused"), Input->GetBoolField(TEXT("brake")));

    const TCHAR* Pose = TEXT(R"({"x_cm":10,"y_cm":-2,"z_cm":3,"yaw_deg":-90,"pitch_deg":0,)")
        TEXT(R"("s_m":5175,"speed_mps":0,"steer":0,"health":100,"reversing":false,)")
        TEXT(R"("parked":true,"loaded":true,"serviced":false,"in_zone":false})");
    const FString First = FString::Printf(
        TEXT(R"({"v":2,"kind":"state","token":"%s","seq":1,"action_ack":1,"elapsed_s":0,)")
        TEXT(R"("phase":"waiting","yielding_truck":"B","done":false,"success":false,"a":%s,"b":%s})"), *Token, Pose, Pose);
    auto Reply = [&](FSocket& Sender, const FString& Data)
    {
        FTCHARToUTF8 Bytes(*Data);
        int32 Sent = 0;
        TestTrue(TEXT("Reply sent"), Sender.SendTo(reinterpret_cast<const uint8*>(Bytes.Get()), Bytes.Length(),
            Sent, *ClientAddr) && Sent == Bytes.Length());
    };
    FTianmenDeliveryFrame Frame;
    auto Other = Net->CreateUniqueSocket(NAME_DGram, TEXT("OtherTest"), FNetworkProtocolTypes::IPv4);
    if (!TestTrue(TEXT("Second sender"), Other.IsValid())) { return false; }
    Reply(*Other, First);
    Reply(*Server, First.Replace(*Token, TEXT("wrong")));
    Reply(*Server, First.Replace(TEXT("\"seq\":1"), TEXT("\"seq\":3")));
    Reply(*Server, First.Replace(TEXT("\"seq\":1"), TEXT("\"seq\":1.5")));
    Reply(*Server, First.Replace(TEXT("\"health\":100"), TEXT("\"health\":101")));
    Reply(*Server, First.Replace(TEXT("\"steer\":0"), TEXT("\"steer\":\"0\"")));
    Reply(*Server, First.Replace(TEXT("\"done\":false"), TEXT("\"done\":0")));
    Reply(*Server, First.Replace(TEXT("\"yielding_truck\":\"B\""), TEXT("\"yielding_truck\":\"C\"")));
    TestFalse(TEXT("Foreign, malformed and future replies rejected"), Client.Receive(Frame));
    Reply(*Server, First.Replace(TEXT("\"phase\""), TEXT("\"route\":\"long\",\"difficulty\":\"hard\",\"phase\"")));
    TestFalse(TEXT("Reject a state for another route and difficulty"), Client.Receive(Frame));
    Reply(*Server, First);
    Reply(*Server, First.Replace(TEXT("\"seq\":1"), TEXT("\"seq\":2")));
    Reply(*Server, First);
    if (!TestTrue(TEXT("Read newest valid reply"), Client.Receive(Frame))) { return false; }
    TestEqual(TEXT("Latest sequence"), Frame.Seq, 2);
    TestEqual(TEXT("Action ack"), Frame.ActionAck, 1);
    TestEqual(TEXT("B is yielding"), Frame.YieldingTruck, FString(TEXT("B")));
    TestEqual(TEXT("Road position"), Frame.A.RoadCm, FVector(10, -2, 3));
    TestTrue(TEXT("Other vehicle parked"), Frame.B.bParked);
    Reply(*Server, First);
    TestFalse(TEXT("Replay ignored"), Client.Receive(Frame));
    TestEqual(TEXT("No rollback on failed read"), Frame.Seq, 2);
    FTianmenDeliveryLink Downhill;
    if (!TestTrue(TEXT("Open downhill seat"), Downhill.Open(Endpoint->GetPort(), Token, {true}))) { return false; }
    Downhill.Send(0, 0, false, 0, true, 1, TEXT("park"), false);
    Input = ReadInput();
    if (!TestTrue(TEXT("Received B input"), Input.IsValid())) { return false; }
    TestEqual(TEXT("Client confirms selected seat"), Input->GetStringField(TEXT("player")), FString(TEXT("B")));
    Reply(*Server, First);
    if (!TestTrue(TEXT("B reads the same physical snapshot"), Downhill.Receive(Frame))) { return false; }
    TestTrue(TEXT("Downhill driver sees B, AI gets A"), &Frame.Player() == &Frame.B && &Frame.Teammate() == &Frame.A);
    FTianmenDeliveryLink Long;
    TestFalse(TEXT("Reject unknown route"), Long.Open(Endpoint->GetPort(), Token, {false, TEXT("bad")}));
    const FTianmenDeliveryOptions Trip{true, TEXT("long"), TEXT("hard")};
    if (!TestTrue(TEXT("Open hard long haul"), Long.Open(Endpoint->GetPort(), Token, Trip))) { return false; }
    Long.Send(0, 0, false, 0, true, 1, TEXT("park"), false);
    Input = ReadInput();
    if (!TestTrue(TEXT("Received long input"), Input.IsValid())) { return false; }
    TestEqual(TEXT("Long route confirmation"), Input->GetStringField(TEXT("route")), Trip.Route);
    TestEqual(TEXT("Hard difficulty confirmation"), Input->GetStringField(TEXT("difficulty")), Trip.Difficulty);
    const FString LongReply = First.Replace(TEXT("\"phase\""),
        TEXT(R"("route":"long","difficulty":"hard","start_m":50,"end_m":5950,"bay_center_m":3050,)")
        TEXT(R"("reason":"","falling_truck":"","phase")"));
    Reply(*Server, First);
    Reply(*Server, LongReply.Replace(TEXT("3050"), TEXT("6050")));
    Reply(*Server, LongReply.Replace(TEXT("hard"), TEXT("normal")));
    TestFalse(TEXT("Missing or mismatched trip ignored"), Long.Receive(Frame));
    Reply(*Server, LongReply);
    TestTrue(TEXT("Matched trip decoded"), Long.Receive(Frame));
    TestEqual(TEXT("Selected bay comes from host"), Frame.BayCenterM, 3050.0);
    TestFalse(TEXT("Legacy single seat stays compatible"), Input->HasField(TEXT("shared")));
    FTianmenDeliveryOptions Shared;
    Shared.bShared = true;
    FTianmenDeliveryLink Pair;
    if (!TestTrue(TEXT("Shared A opens"), Pair.Open(Endpoint->GetPort(), Token, Shared))) { return false; }
    Pair.Send(0, 0, true, 0, true, 1, TEXT("park"), false);
    Input = ReadInput();
    if (!TestTrue(TEXT("Two-player capability"), Input && Input->GetBoolField(TEXT("shared")))) { return false; }
    Reply(*Server, First);
    const auto WithStatus = [&](const TCHAR* Value)
    {
        return First.Replace(TEXT("\"phase\""), *FString::Printf(TEXT("\"status\":\"%s\",\"phase\""), Value));
    };
    Reply(*Server, WithStatus(TEXT("invalid")));
    TestFalse(TEXT("No status or invalid status must not release a shared seat"), Pair.Receive(Frame));
    Reply(*Server, WithStatus(TEXT("waiting")));
    TestTrue(TEXT("Waiting seat cannot drive"), Pair.Receive(Frame) && Frame.InputBlocked());
    Pair.Send(0, 0, true, 0, true, 1, TEXT(""), false);
    Reply(*Server, WithStatus(TEXT("")).Replace(TEXT("\"seq\":1"), TEXT("\"seq\":2")));
    TestTrue(TEXT("Live seat can drive"), Pair.Receive(Frame) && !Frame.InputBlocked());
    Pair.Send(0, 0, true, 0, true, 1, TEXT(""), false);
    const FString Recovery = WithStatus(TEXT("reset_required")).Replace(TEXT("\"seq\":1"), TEXT("\"seq\":3,\"peer\":\"offline\""));
    Reply(*Server, Recovery.Replace(TEXT("offline"), TEXT("unknown")));
    TestFalse(TEXT("Invalid peer status rejected"), Pair.Receive(Frame));
    Reply(*Server, Recovery);
    TestTrue(TEXT("Reset prompt keeps seat blocked"), Pair.Receive(Frame) && Frame.InputBlocked());
    TestEqual(TEXT("Peer status independent of parked pose"), Frame.Peer, FString(TEXT("offline")));
    int32 Seq = 3;
    for (const auto* Status : {TEXT("host_offline"), TEXT("host_retry"), TEXT("both_offline")})
    {
        Pair.Send(0, 0, true, 0, true, 1, TEXT(""), false);
        const FString PausePacket = WithStatus(Status).Replace(TEXT("\"seq\":1"), *FString::Printf(TEXT("\"seq\":%d"), ++Seq))
            .Replace(TEXT("\"health\""), TEXT("\"collisions\":7,\"health\""));
        Reply(*Server, PausePacket.Replace(TEXT("\"collisions\":7"), TEXT("\"collisions\":-1")));
        TestFalse(TEXT("Bad collision count cannot replace the last pose"), Pair.Receive(Frame));
        Reply(*Server, PausePacket);
        TestTrue(TEXT("Host pause cannot release either truck"), Pair.Receive(Frame) && Frame.InputBlocked());
        TestEqual(TEXT("Pause identity preserved"), Frame.Status, FString(Status));
        TestEqual(TEXT("Authoritative contact count"), Frame.Player().Collisions, 7);
    }
    return true;
}
#endif
