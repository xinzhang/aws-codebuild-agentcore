#!/bin/bash

unset AWS_ACCESS_KEY_ID
unset AWS_SECRET_ACCESS_KEY
unset AWS_SESSION_TOKEN

export AWS_PROFILE=dev
export AWS_REGION=ap-southeast-2
export AWS_DEFAULT_REGION=ap-southeast-2

export AWS_ACCOUNT_ID=$(aws sts get-caller-identity \
    --query Account \
    --output text) || return 1

echo "AWS Profile: $AWS_PROFILE"
echo "AWS Region: $AWS_REGION"
echo "AWS Account: $AWS_ACCOUNT_ID"