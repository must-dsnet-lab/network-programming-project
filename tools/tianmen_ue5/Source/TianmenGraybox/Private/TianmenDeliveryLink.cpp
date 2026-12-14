#include "TianmenDeliveryLink.h"

#include "Dom/JsonObject.h"
#include "HAL/PlatformMisc.h"
#include "IPAddress.h"
#include "Policies/CondensedJsonPrintPolicy.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"
#include "Sockets.h"

namespace TianmenDelivery
{
// FJsonValue can convert strings and numbers implicitly. Keep the two sides
// of the transport strict, especially for action acknowledgements and brakes.
static bool Number(const FJsonObject& Object, FStringView Key, double& Out, double Low, double High)
{
    return Object.HasTypedField<EJson::Number>(Key) && Object.TryGetNumberField(Key, Out)
        && FMath::IsFinite(Out) && Out >= Low && Out <= High;
}

static bool Integer(const FJsonObject& Object, FStringView Key, int32& Out, int32 Low, int32 High)
{
    double Value;
    if (!Number(Object, Key, Value, Low, High)) { return false; }
    Out = static_cast<int32>(Value);
    return Out == Value;
}

static bool Flag(const FJsonObject& Object, FStringView Key, bool& Out)
{
    return Object.HasTypedField<EJson::Boolean>(Key) && Object.TryGetBoolField(Key, Out);
}

static bool ReadPose(const FJsonObject& State, FStringView Key, FTianmenDeliveryPose& Pose)
{
    const TSharedPtr<FJsonObject>* Value = nullptr;
    if (!State.TryGetObjectField(Key, Value) || !Value || !Value->IsValid()) { return false; }
    const FJsonObject& Car = **Value;
    return Number(Car, TEXT("x_cm"), Pose.RoadCm.X, -1.e6, 1.e6)
        && Number(Car, TEXT("y_cm"), Pose.RoadCm.Y, -1.e6, 1.e6)
        && Number(Car, TEXT("z_cm"), Pose.RoadCm.Z, -1.e6, 1.e6)
        && Number(Car, TEXT("yaw_deg"), Pose.Yaw, -180, 180)
        && Number(Car, TEXT("pitch_deg"), Pose.Pitch, -90, 90)
        && Number(Car, TEXT("s_m"), Pose.StationM, 0, 6000)
        && Number(Car, TEXT("speed_mps"), Pose.SpeedMps, 0, 1000)
        && Number(Car, TEXT("steer"), Pose.Steer, -1, 1)
        && Number(Car, TEXT("health"), Pose.Health, 0, 100)
        && Flag(Car, TEXT("reversing"), Pose.bReversing)
        && Flag(Car, TEXT("parked"), Pose.bParked)
        && Flag(Car, TEXT("loaded"), Pose.bLoaded)
        && Flag(Car, TEXT("serviced"), Pose.bServiced)
        && Flag(Car, TEXT("in_zone"), Pose.bInZone);
}

static bool Decode(const FString& Packet, const FString& Token, int32 LastReceived, int32 LastSent,
    int32 LastAction, FTianmenDeliveryFrame& Frame)
{
    TSharedPtr<FJsonObject> State;
    if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Packet), State) || !State) { return false; }
    FString Echo, Kind;
    double Version;
    return Number(*State, TEXT("v"), Version, 2, 2)
        && State->TryGetStringField(TEXT("kind"), Kind) && Kind.Equals(TEXT("state"), ESearchCase::CaseSensitive)
        && State->HasTypedField<EJson::String>(TEXT("token")) && State->TryGetStringField(TEXT("token"), Echo)
        && Echo.Equals(Token, ESearchCase::CaseSensitive)
        && Integer(*State, TEXT("seq"), Frame.Seq, 1, LastSent) && Frame.Seq > LastReceived
        && Integer(*State, TEXT("action_ack"), Frame.ActionAck, 0, LastAction)
        && Number(*State, TEXT("elapsed_s"), Frame.ElapsedS, 0, MAX_int32)
        && State->HasTypedField<EJson::String>(TEXT("phase")) && State->TryGetStringField(TEXT("phase"), Frame.Phase)
        && !Frame.Phase.IsEmpty() && Frame.Phase.Len() <= 64
        && State->HasTypedField<EJson::String>(TEXT("yielding_truck"))
        && State->TryGetStringField(TEXT("yielding_truck"), Frame.YieldingTruck)
        && (Frame.YieldingTruck.IsEmpty() || Frame.YieldingTruck.Equals(TEXT("A"), ESearchCase::CaseSensitive)
            || Frame.YieldingTruck.Equals(TEXT("B"), ESearchCase::CaseSensitive))
        && Flag(*State, TEXT("done"), Frame.bDone)
        && Flag(*State, TEXT("success"), Frame.bSuccess)
        && ReadPose(*State, TEXT("a"), Frame.A) && ReadPose(*State, TEXT("b"), Frame.B);
}
}

bool FTianmenDeliveryLink::Open(bool bDownhill)
{
    const FString Port = FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_UE_BRIDGE_PORT"));
    if (Port.IsEmpty() || Port.Len() > 5 || !Port.IsNumeric()) { return false; }
    return Open(FCString::Atoi(*Port), FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_UE_BRIDGE_TOKEN")), bDownhill);
}

bool FTianmenDeliveryLink::Open(int32 Port, const FString& SessionToken, bool bDownhill)
{
    if (Socket || Port < 1 || Port > 65535 || SessionToken.Len() != 32) { return false; }
    for (TCHAR Digit : SessionToken)
    {
        if (!FChar::IsHexDigit(Digit)) { return false; }
    }
    ISocketSubsystem* Net = ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM);
    if (!Net) { return false; }
    auto Local = Net->CreateUniqueSocket(NAME_DGram, TEXT("TianmenDelivery"), FNetworkProtocolTypes::IPv4);
    Endpoint = Net->CreateInternetAddr(FNetworkProtocolTypes::IPv4);
    Endpoint->SetLoopbackAddress();
    Endpoint->SetPort(0);
    if (!Local || !Local->Bind(*Endpoint) || !Local->SetNonBlocking(true)) { return false; }
    Endpoint->SetPort(Port);
    Sender = Net->CreateInternetAddr(FNetworkProtocolTypes::IPv4);
    Socket = MoveTemp(Local);
    Token = SessionToken;
    bPlayerB = bDownhill;
    return true;
}

void FTianmenDeliveryLink::Send(double Throttle, double Steer, bool bBrake, int32 Limit, bool bFocused,
    int32 ActionId, const FString& Action, bool bFinishedAck)
{
    if (!Socket || LastSent == MAX_int32 || !FMath::IsFinite(Throttle) || !FMath::IsFinite(Steer)) { return; }
    FString Packet;
    auto Writer = TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Packet);
    Writer->WriteObjectStart();
    Writer->WriteValue(TEXT("v"), 2);
    Writer->WriteValue(TEXT("kind"), TEXT("input"));
    if (bPlayerB) { Writer->WriteValue(TEXT("player"), TEXT("B")); }
    Writer->WriteValue(TEXT("token"), Token);
    Writer->WriteValue(TEXT("seq"), LastSent + 1);
    Writer->WriteValue(TEXT("throttle"), bFocused ? FMath::Clamp(Throttle, -1.0, 1.0) : 0.0);
    Writer->WriteValue(TEXT("steer"), bFocused ? FMath::Clamp(Steer, -1.0, 1.0) : 0.0);
    Writer->WriteValue(TEXT("brake"), bBrake || !bFocused);
    Writer->WriteValue(TEXT("limit"), Limit);
    Writer->WriteValue(TEXT("focused"), bFocused);
    Writer->WriteValue(TEXT("action_id"), ActionId);
    Writer->WriteValue(TEXT("action"), Action);
    Writer->WriteValue(TEXT("finished_ack"), bFinishedAck);
    Writer->WriteObjectEnd();
    if (!Writer->Close()) { return; }
    FTCHARToUTF8 Bytes(*Packet);
    int32 Sent = 0;
    if (Socket->SendTo(reinterpret_cast<const uint8*>(Bytes.Get()), Bytes.Length(), Sent, *Endpoint)
        && Sent == Bytes.Length())
    {
        ++LastSent;
        LastAction = FMath::Max(LastAction, ActionId);
    }
}

bool FTianmenDeliveryLink::Receive(FTianmenDeliveryFrame& Out)
{
    if (!Socket) { return false; }
    // Bound the work per game tick even when a backlog of packets is present.
    bool bUpdated = false;
    uint8 Buffer[4097];
    for (int32 Index = 0; Index < 32; ++Index)
    {
        int32 Count = 0;
        if (!Socket->RecvFrom(Buffer, sizeof(Buffer), Count, *Sender) || Count <= 0) { break; }
        if (Count >= int32(sizeof(Buffer)) || !(*Sender == *Endpoint)) { continue; }
        const FUTF8ToTCHAR Text(reinterpret_cast<const ANSICHAR*>(Buffer), Count);
        FTianmenDeliveryFrame Candidate;
        if (TianmenDelivery::Decode(FString(Text.Length(), Text.Get()), Token, LastReceived, LastSent,
            LastAction, Candidate))
        {
            LastReceived = Candidate.Seq;
            Candidate.bPlayerB = bPlayerB;
            Out = MoveTemp(Candidate);
            bUpdated = true;
        }
    }
    return bUpdated;
}
